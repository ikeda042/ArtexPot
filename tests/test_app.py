import json
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi.testclient import TestClient

from artexpot.app import create_app
from artexpot.events import AUTH_ROUTES, RESOURCE_ROUTES, TOKEN_ROUTES, Event
from artexpot.trap import TOKEN_LIFETIME


def captured(capsys) -> list[Event]:
    return [Event.model_validate_json(line) for line in capsys.readouterr().out.splitlines()]


def issue(client) -> str:
    for path in ("/token", "/oauth2/token"):
        assert client.post(path).status_code == 401
    response = client.post("/oauth/token")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["token_type"] == "Bearer"
    assert response.json()["expires_in"] == TOKEN_LIFETIME
    return response.json()["access_token"]


@pytest.mark.parametrize("route", sorted(TOKEN_ROUTES))
def test_only_post_advances_counter(client, route):
    for _ in range(4):
        assert client.get(route).status_code == 401
    assert client.post(route).status_code == 401
    assert client.post(route + "/").status_code == 401
    assert client.post(route).status_code == 200
    assert client.post(route).status_code == 401


@pytest.mark.parametrize("route", sorted(AUTH_ROUTES | RESOURCE_ROUTES))
def test_decoys_never_grant_access(client, route):
    response = client.get(route, headers={"Authorization": "Bearer unknown"})
    assert response.status_code == (400 if route in AUTH_ROUTES else 401)
    assert "location" not in response.headers
    assert "error" in response.json()


@pytest.mark.parametrize("path", ["/", "/docs", "/redoc", "/openapi.json", "/metrics", "/report"])
def test_no_public_management_surface(client, path):
    assert client.get(path).status_code == 404


def test_health_check_does_not_generate_events(client, capsys):
    assert client.get("/healthz").json() == {"ok": True}
    assert captured(capsys) == []


def test_reuse_correlates_across_routes_and_sources(monkeypatch, capsys):
    monkeypatch.setenv("DELAY_STEP_MS", "300")
    monkeypatch.setenv("MAX_DELAY_MS", "500")
    sleep = AsyncMock()
    monkeypatch.setattr("artexpot.app.asyncio.sleep", sleep)
    with TestClient(create_app()) as client:
        token = issue(client)
        for path in ("/api/v1/me", "/private/secret", "/token"):
            response = client.post(
                path, headers={"Authorization": f"bEaReR  {token}", "User-Agent": "another"}
            )
            assert response.status_code == 401
            assert response.json()["error"] == "invalid_token"
            assert "Bearer" in response.headers["www-authenticate"]
    attempts = captured(capsys)
    minted, *reuses = attempts[2:]
    assert minted.event == "token_issued"
    assert minted.uses == 0
    assert [event.route for event in reuses] == ["/api/v1/me", "other", "/token"]
    assert [event.uses for event in reuses] == [1, 2, 3]
    assert [event.delay_ms for event in reuses] == [300, 500, 500]
    assert [call.args[0] for call in sleep.await_args_list] == [0.3, 0.5, 0.5]
    for event in reuses:
        assert event.event == "token_reused"
        assert event.source != minted.source
        assert event.issued_to == minted.source
        assert event.token_id == minted.token_id


def test_does_not_accept_modified_or_foreign_tokens(client, capsys):
    token = issue(client)
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == TOKEN_LIFETIME
    assert claims["aud"] == "urn:artexpot:decoy"
    forged = jwt.encode(claims, "x" * 32, algorithm="HS256")
    captured(capsys)
    for header in (
        "Basic " + token,
        "Bearer " + token + "a",
        f"Bearer {forged}",
        "Bearer " + "x" * 5000,
    ):
        assert client.get("/userinfo", headers={"Authorization": header}).status_code == 401
    events = captured(capsys)
    assert len(events) == 4
    assert all(event.event == "resource_denied" for event in events)


def test_logs_are_allowlisted_and_free_of_request_secrets(client, capsys):
    secret = "private-marker"
    token = issue(client)
    response = client.post(
        f"/{secret}?q={secret}",
        content=secret,
        headers={
            "user-agent": secret,
            "cookie": f"sid={secret}",
            "x-forwarded-for": "192.0.2.1",
            "authorization": f"Bearer {token}",
        },
    )
    log = capsys.readouterr().out
    for value in (secret, token, "192.0.2.1", "testclient"):
        assert value not in log + response.text
    assert json.loads(log.splitlines()[-1])["route"] == "other"


@pytest.mark.parametrize("behind", [True, False])
def test_proxy_trust_is_explicit(monkeypatch, behind, capsys, store):
    if behind:
        monkeypatch.setenv("ARTEXPOT_HOST", "auth.example.test")
        monkeypatch.setenv("BEHIND_TRAEFIK", "1")
    with TestClient(create_app(store)) as client:
        for header in ("192.0.2.8, 192.0.2.2", "192.0.2.9, 192.0.2.2", "192.0.2.3", "bad", ""):
            client.get("/api/v1/me", headers={"X-Forwarded-For": header})
    a, b, c, invalid, empty = captured(capsys)
    assert a.source == b.source
    assert (a.source != c.source) == behind
    assert invalid.source == empty.source


def test_disabling_issuance(monkeypatch):
    monkeypatch.setenv("ISSUE_AFTER", "0")
    with TestClient(create_app()) as client:
        for _ in range(6):
            assert client.post("/token").status_code == 401


def test_disabling_delay_preserves_signal(monkeypatch, capsys):
    monkeypatch.setenv("MAX_DELAY_MS", "0")
    with TestClient(create_app()) as client:
        token = issue(client)
        client.get("/userinfo", headers={"Authorization": "Bearer " + token})
    event = captured(capsys)[-1]
    assert event.event == "token_reused"
    assert event.delay_ms == 0
