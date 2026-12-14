"""Opt-in worker. Only this container receives the webhook URLs and outbound network."""

import json
import os
import re
import time
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from artexpot.config import Settings
from artexpot.events import Event
from artexpot.storage import Store, cursors, events

ENDPOINTS = {
    "slack": ("hooks.slack.com", r"/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+"),
    "discord": ("discord.com", r"/api/webhooks/[0-9]+/[A-Za-z0-9_.-]+"),
}
MAX_AGE = 300


@dataclass
class Destination:
    channel: str
    path: str = field(repr=False)
    attempts: int = 0
    retry_at: float = 0
    pending_id: int | None = None

    @classmethod
    def parse(cls, channel: str, url: str):
        host, pattern = ENDPOINTS[channel]
        prefix = f"https://{host}"
        if url.startswith(prefix) and re.fullmatch(pattern, url[len(prefix) :]):
            return cls(channel, url[len(prefix) :])
        raise ValueError(f"Invalid {channel.upper()}_WEBHOOK_URL")

    def send(self, site: str, event: Event) -> tuple[int, int]:
        reasons = ", ".join(reason.replace("_", " ") for reason in event.alerts or [])
        message = (
            f"ArtexPot · {site} · {reasons}\n{event.ts.isoformat()} · "
            f"{event.method} {event.route} · HTTP {event.status}\n"
            f"Session {event.session_id} · Token {event.token_id or 'none'} · "
            f"Signals {', '.join(event.signals or []) or 'none'}"
        )
        payload = (
            {"text": message, "mrkdwn": False}
            if self.channel == "slack"
            else {"content": message, "allowed_mentions": {"parse": []}}
        )
        # HTTPSConnection uses certificate verification and never follows redirects.
        conn = HTTPSConnection(ENDPOINTS[self.channel][0], timeout=3)
        try:
            conn.request(
                "POST", self.path, json.dumps(payload), {"Content-Type": "application/json"}
            )
            response = conn.getresponse()
            retry = response.getheader("Retry-After", "")
            return response.status, int(retry) if re.fullmatch(r"[0-9]{1,5}", retry) else 0
        except (HTTPException, OSError):
            return 0, 0
        finally:
            conn.close()


def next_alert(store: Store, channel: str):
    with store.engine.begin() as db:
        last = db.scalar(select(cursors.c.last_id).where(cursors.c.channel == channel))
        if last is None:
            # Enabling a provider for the first time never exports historical events.
            latest = db.scalar(select(func.max(events.c.id))) or 0
            db.execute(insert(cursors).values(channel=channel, last_id=latest))
            return None
        return db.execute(
            select(events.c.id, events.c.body)
            .where(
                events.c.alert.is_(True),
                events.c.id > last,
                events.c.recorded >= int(time.time()) - MAX_AGE,
            )
            .order_by(events.c.id)
            .limit(1)
        ).first()


def dispatch(store: Store, site: str, target: Destination) -> None:
    if target.retry_at > time.monotonic():
        return
    row = next_alert(store, target.channel)
    if not row:
        return
    if row.id != target.pending_id:
        target.attempts = 0
        target.pending_id = row.id
    try:
        event = Event.model_validate_json(row.body)
        status, retry = target.send(site, event)
    except ValidationError:
        status, retry = 400, 0
    if not 200 <= status < 300:
        target.attempts += 1
        transient = status in {0, 408, 429} or status >= 500
        if transient:
            target.retry_at = time.monotonic() + max(2**target.attempts, retry)
        if transient and target.attempts < 3:
            print(f"{target.channel} delivery failed ({status}), retry scheduled", flush=True)
            return
        print(f"{target.channel} alert dropped ({status})", flush=True)
    with store.engine.begin() as db:
        db.execute(
            update(cursors).where(cursors.c.channel == target.channel).values(last_id=row.id)
        )


def main() -> None:
    targets = [
        Destination.parse(channel, url)
        for channel in ENDPOINTS
        if (url := os.getenv(f"{channel.upper()}_WEBHOOK_URL"))
    ]
    if not targets:
        raise SystemExit("Set SLACK_WEBHOOK_URL or DISCORD_WEBHOOK_URL in the alerts profile")
    site = Settings.from_env().host
    store = Store()
    print("Alert worker started for " + ", ".join(t.channel for t in targets), flush=True)
    while True:
        ready = True
        for target in targets:
            try:
                dispatch(store, site, target)
            except SQLAlchemyError:
                ready = False
                print("Alert database unavailable, retrying", flush=True)
        if ready:
            Path("/tmp/ready").touch()
        time.sleep(1)


if __name__ == "__main__":
    main()
