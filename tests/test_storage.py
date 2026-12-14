import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError

from artexpot.app import Sensor
from artexpot.config import Settings
from artexpot.events import Event
from artexpot.storage import events, tokens


def test_expiry_and_capacity(store, monkeypatch):
    sensor = Sensor(Settings(issue_after=1), store)
    sensor.handle("0" * 16, "/token", "POST", "")
    with store.engine.begin() as db:
        db.execute(update(events).values(recorded=int(time.time()) - 86401))
        db.execute(update(tokens).values(expires=0))
    store.prune(1)
    with store.engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(tokens)) == 0
    assert store.recent(5) == []
    monkeypatch.setattr("artexpot.storage.EVENT_LIMIT", 2)
    for route in ("/api", "/api/v1", "/api/v1/projects"):
        sensor.handle("0" * 16, route, "GET", "")
    store.prune(7)
    last = [Event.model_validate_json(line).route for line in store.recent(5)]
    assert last == ["/api/v1", "/api/v1/projects"]


def test_atomic_rollback(store, monkeypatch):
    def fail(*args):
        raise OperationalError("injected failure", (), None)

    monkeypatch.setattr("artexpot.app.record", fail)
    sensor = Sensor(Settings(issue_after=1), store)
    with pytest.raises(OperationalError):
        sensor.handle("0" * 16, "/token", "POST", "")
    with store.engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(tokens)) == 0
    assert store.recent(5) == []


def test_parallel_replays_have_distinct_counts(store):
    sensor = Sensor(Settings(issue_after=1), store)
    with store.engine.begin() as db:
        token, _ = sensor.trap.attempt(db, "0" * 16, "1" * 16)

    def replay(_):
        return sensor.handle("2" * 16, "other", "GET", "Bearer " + token)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(replay, range(12)))
    assert all(response.status_code == 401 for response, _ in results)
    lines = store.recent(20)
    assert all(token not in line for line in lines)
    observed = [Event.model_validate_json(line) for line in lines]
    assert [e.uses for e in observed] == list(range(1, 13))
    assert observed[0].alerts == ["first_reuse", "source_changed"]
    assert sum("first_reuse" in e.alerts for e in observed) == 1


def test_api_fails_closed_on_persistence_error(client, monkeypatch, capsys):
    def fail(*args):
        raise OperationalError("database-private-marker", (), None)

    monkeypatch.setattr("artexpot.app.record", fail)
    for _ in range(3):
        response = client.post("/token")
        assert response.status_code == 503
        assert response.json() == {"error": "temporarily_unavailable"}
        assert response.headers["cache-control"] == "no-store"
    assert not capsys.readouterr().out
