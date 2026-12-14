import pytest

from artexpot.config import Settings
from artexpot.trap import ATTEMPT_WINDOW, TOKEN_LIFETIME, Trap


@pytest.mark.parametrize(
    "host",
    [
        "",
        "localhost",
        "*.example.com",
        "foo",
        "auth.example.com:443",
        "https://auth.example.com",
        "auth.example.com/",
        "example.com\n",
        "127.0.0.1",
        "x..example.com",
        "x-.example.com",
        "x" * 64 + ".example.com",
        "test`) || Host(`example.com",
    ],
)
def test_invalid_host(host):
    with pytest.raises(ValueError, match="HOST"):
        Settings(host=host, behind_traefik=True)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("issue_after", -1),
        ("issue_after", 101),
        ("delay_step_ms", -1),
        ("max_delay_ms", 5001),
        ("retention_days", 0),
        ("retention_days", 91),
    ],
)
def test_invalid_settings(field, value):
    with pytest.raises(ValueError):
        Settings(**{field: value})


def test_counters_expire_and_are_isolated(store):
    now = 100
    trap = Trap(Settings(issue_after=2), store.source_key, clock=lambda: now)
    with store.engine.begin() as db:
        assert trap.attempt(db, "alex", "a") is None
        assert trap.attempt(db, "jules", "b") is None
        now += ATTEMPT_WINDOW
        assert trap.attempt(db, "alex", "a") is None
        assert trap.attempt(db, "alex", "a") is not None
        assert trap.attempt(db, "jules", "b") is None


def test_reuse_does_not_extend_expiry(store, monkeypatch):
    now = 1000
    monkeypatch.setattr("artexpot.trap.time.time", lambda: now)
    trap = Trap(Settings(issue_after=1), store.source_key)
    with store.engine.begin() as db:
        token, canary = trap.attempt(db, "alex", "a")
        now += TOKEN_LIFETIME - 1
        assert trap.match(db, f"Bearer {token}", "alex").token_id == canary.token_id
        now += 1
        assert trap.match(db, f"Bearer {token}", "alex") is None


def test_eviction_bounds_counters_and_token_storage(store, monkeypatch):
    monkeypatch.setattr("artexpot.storage.TOKEN_LIMIT", 1)
    trap = Trap(Settings(issue_after=2), store.source_key, capacity=1)
    with store.engine.begin() as db:
        for source in ("first", "next", "first"):
            assert trap.attempt(db, source, source) is None
        old, _ = trap.attempt(db, "first", "first")
        assert trap.attempt(db, "next", "next") is None
        new, _ = trap.attempt(db, "next", "next")
    assert old != new
    store.prune(7)
    with store.engine.begin() as db:
        assert trap.match(db, f"Bearer {old}", "next") is None
        assert trap.match(db, f"Bearer {new}", "next") is not None


def test_new_process_can_correlate_only_on_same_host(store):
    settings = Settings(host="auth.example.test", issue_after=1)
    original = Trap(settings, store.source_key)
    restarted = Trap(settings, store.source_key)
    other = Trap(Settings(host="other.example.test"), store.source_key)
    with store.engine.begin() as db:
        token, issued = original.attempt(db, "alex", "a")
        assert other.match(db, f"Bearer {token}", "alex") is None
        replay = restarted.match(db, f"Bearer {token}", "jules")
        assert replay.session_id == issued.session_id
        assert replay.first_change
        assert not restarted.match(db, f"Bearer {token}", "jules").first_change
    assert original.source_id("192.0.2.5", "app") == restarted.source_id("192.0.2.5", "app")
    assert original.source_id("192.0.2.5", "app") != other.source_id("192.0.2.5", "app")
