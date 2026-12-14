"""Inspect the real MariaDB transaction history from the test API container."""

import sys
import time

from sqlalchemy import select

from artexpot.events import Event
from artexpot.storage import Store, cursors

store = Store()
if "ready" in sys.argv:
    for _ in range(20):
        with store.engine.connect() as db:
            if set(db.scalars(select(cursors.c.channel))) == {"slack", "discord"}:
                break
        time.sleep(0.5)
    else:
        raise AssertionError("Notification cursors missing")
else:
    data = store.recent(500)
    assert all("private-marker" not in line and "eyJ" not in line for line in data)
    events = [Event.model_validate_json(line) for line in data]
    issued = next(event for event in events if event.event == "token_issued")
    replays = [e for e in events if e.token_id == issued.token_id and e.uses]
    assert [e.uses for e in replays] == [1, 2]
    assert all(e.session_id == issued.session_id for e in replays)
    assert replays[0].source == issued.source != replays[1].source
    assert replays[1].alerts == ["source_changed"]
    assert any(e.alerts == ["automation"] for e in events)
    print("Persistent session, replay count, source change and automation verified.")
