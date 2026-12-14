from unittest.mock import AsyncMock

import jwt
from fastapi.testclient import TestClient

from artexpot.activity import SESSION_IDLE, Activity, History
from artexpot.app import create_app
from artexpot.catalog import CATALOG
from tests.test_app import captured, issue


def test_session_expiry_and_capacity():
    now = 1
    activity = Activity(lambda: now, capacity=1)
    first = activity.session("a")
    assert activity.session("a") == first
    other = activity.session("b")
    assert first != other
    now += SESSION_IDLE
    assert activity.session("b") != other
    assert len(activity.sessions) == 1


def test_cadence_requires_four_similar_gaps():
    history = History()
    for i in range(4):
        assert history.observe(i, "other") == (i + 1 if i < 3 else 3, [], False)
    assert history.observe(4, "other") == (3, ["regular_timing"], False)
    assert history.observe(5.7, "other") == (2, [], False)


def test_ordered_tree_walk_and_burst_notify_once():
    history = History()
    for i, route in enumerate([*CATALOG, "/api/v1/projects/demo/keys"]):
        recent, signals, notify = history.observe(i * 0.01, route)
    assert (recent, signals, notify) == (5, ["burst", "route_sequence"], True)
    for i in range(50):
        assert not history.observe(1 + i * 0.01, "/api")[2]
    assert len(history.samples) == 32
    assert history.observe(10, "/api") == (1, [], False)


def test_unrelated_and_slow_routes_are_not_a_sequence():
    history = History()
    for i, route in enumerate(["/api", "/api/v1/projects", "/api/v1", *CATALOG]):
        assert "route_sequence" not in history.observe(i * 2, route)[1]


def test_read_only_tree_is_discoverable(client, capsys):
    version = client.get("/api").json()["versions"][0]
    projects = client.get(version).json()["projects"]
    detail = client.get(projects).json()["items"][0]["href"]
    links = client.get(detail).json()["links"]
    assert set(links) == {"keys", "audit"}
    for link in links.values():
        assert link.startswith("/api/v1/projects/demo/")
        assert client.get(link).status_code == 401
    assert client.post(detail, json={"name": "private-marker"}).status_code == 401
    assert client.get(detail).json()["name"] == "Sandbox"
    events = captured(capsys)
    assert events[4].alerts == ["automation"]
    assert events[4].signals == ["burst", "route_sequence"]
    assert sum("automation" in event.alerts for event in events) == 1


def test_adaptive_delay_applies_without_token_and_caps(monkeypatch, capsys):
    monkeypatch.setenv("MAX_DELAY_MS", "300")
    sleep = AsyncMock()
    monkeypatch.setattr("artexpot.app.asyncio.sleep", sleep)
    with TestClient(create_app()) as client:
        for _ in range(7):
            client.get("/api")
    assert [e.delay_ms for e in captured(capsys)] == [0, 0, 0, 0, 250, 300, 300]
    assert [c.args[0] for c in sleep.await_args_list] == [0.25, 0.3, 0.3]


def test_bearer_wins_over_catalog_and_tracks_new_peer(store, monkeypatch, capsys):
    monkeypatch.setenv("BEHIND_TRAEFIK", "1")
    monkeypatch.setenv("ARTEXPOT_HOST", "auth.example.test")
    with TestClient(create_app(store)) as client:
        client.headers["X-Forwarded-For"] = "192.0.2.1"
        token = issue(client)
        claims = jwt.decode(token, options={"verify_signature": False})
        for ip in ("192.0.2.1", "192.0.2.2", "192.0.2.3"):
            response = client.get(
                "/api", headers={"X-Forwarded-For": ip, "Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 401
    events = captured(capsys)
    assert {e.session_id for e in events} == {claims["sid"]}
    assert len({e.source for e in events}) == 3
    assert [e.alerts for e in events[3:]] == [["first_reuse"], ["source_changed"], []]


def test_unique_tokens_and_sessions(client, capsys):
    one = issue(client)
    two = issue(client)
    client.headers["User-Agent"] = "another"
    three = issue(client)
    assert len({one, two, three}) == 3
    a, b, c = [e for e in captured(capsys) if e.event == "token_issued"]
    assert a.session_id == b.session_id != c.session_id
    assert len({a.token_id, b.token_id, c.token_id}) == 3


def test_tarpit_does_not_create_its_own_cadence_signal():
    history = History()
    for i in range(5):
        _, signals, _ = history.observe(i, "/userinfo")
        history.delayed.append(True)
    assert "regular_timing" not in signals
