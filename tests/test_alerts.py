import time
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from sqlalchemy import select, update

from artexpot.alerts import MAX_AGE, Destination, dispatch, next_alert
from artexpot.events import Event
from artexpot.storage import cursors, events, record

SITE = "auth.example.test"


def enqueue(store):
    event = Event(
        v=1,
        ts=datetime.now(UTC),
        event="token_reused",
        source="0" * 16,
        method="GET",
        route="/userinfo",
        status=401,
        delay_ms=250,
        token_id="1" * 16,
        issued_to="0" * 16,
        uses=1,
        session_id="2" * 16,
        alerts=["first_reuse"],
    )
    with store.engine.begin() as db:
        record(db, event)


@pytest.mark.parametrize(
    "channel,url",
    [
        ("slack", "http://hooks.slack.com/services/x/y/z"),
        ("slack", "https://hooks.slack.com.example.org/services/a/b/c"),
        ("slack", "https://hooks.slack.com@localhost/services/a/b/c"),
        ("slack", "https://hooks.slack.com/services/a/b/c?foo=x"),
        ("discord", "https://discord.com/api/webhooks/123/test\n"),
        ("discord", "https://discord.com/api/webhooks/123/test/../invalid"),
        ("discord", "http://127.0.0.1/secret"),
    ],
)
def test_only_exact_provider_urls(channel, url):
    with pytest.raises(ValueError) as exc:
        Destination.parse(channel, url)
    assert url not in str(exc.value)


def test_history_skipped_each_channel_independent(store):
    enqueue(store)
    assert next_alert(store, "slack") is None
    assert next_alert(store, "discord") is None
    enqueue(store)
    for channel in ("slack", "discord"):
        target = Destination(channel, "/private")
        target.send = Mock(return_value=(204, 0))
        for _ in range(2):
            dispatch(store, SITE, target)
        target.send.assert_called_once()
        assert target.send.call_args.args[1].token_id == "1" * 16
        assert next_alert(store, channel) is None


def test_retry_budget_and_retry_after(store, monkeypatch, capsys):
    now = 1
    monkeypatch.setattr("artexpot.alerts.time.monotonic", lambda: now)
    target = Destination.parse("slack", "https://hooks.slack.com/services/lab/demo/private")
    assert "private" not in repr(target)
    target.send = Mock(return_value=(429, 15))
    dispatch(store, SITE, target)
    enqueue(store)
    for _ in range(3):
        dispatch(store, SITE, target)
        dispatch(store, SITE, target)
        now += 15
    assert target.send.call_count == 3
    assert next_alert(store, "slack") is None
    assert "private" not in capsys.readouterr().out


def test_redirect_ignored_and_stale_events_skipped(store):
    target = Destination.parse("discord", "https://discord.com/api/webhooks/1/local-fixture")
    target.send = Mock(return_value=(302, 0))
    dispatch(store, SITE, target)
    enqueue(store)
    with store.engine.begin() as db:
        db.execute(update(events).values(recorded=int(time.time()) - MAX_AGE - 10))
    dispatch(store, SITE, target)
    target.send.assert_not_called()
    enqueue(store)
    dispatch(store, SITE, target)
    target.send.assert_called_once()
    with store.engine.connect() as db:
        assert db.scalar(select(cursors.c.last_id)) == 2
