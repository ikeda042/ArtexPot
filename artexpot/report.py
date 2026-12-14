"""Build a portable, offline report from a bounded stream of API log events."""

import argparse
import json
import sys
from collections import deque
from collections.abc import Iterable
from datetime import UTC
from pathlib import Path

from pydantic import ValidationError

from artexpot.events import Event

MAX_EVENTS = 5000


def render(lines: Iterable[str], *, demo: bool = False) -> str:
    events: deque[Event] = deque(maxlen=MAX_EVENTS)
    for line in lines:
        if len(line) > 2048:
            continue
        try:
            event = Event.model_validate_json(line)
        except ValidationError:
            continue
        event.ts = event.ts.astimezone(UTC)
        events.append(event)
    snapshot = {
        "demo": demo,
        "events": [
            event.model_dump(mode="json", exclude_none=True)
            for event in sorted(events, key=lambda e: e.ts)
        ],
    }
    data = json.dumps(snapshot, separators=(",", ":")).replace("<", r"\u003c")
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    return template.replace("<!--SNAPSHOT-->", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", action="store_true", help="Read the latest stored events")
    if parser.parse_args().database:
        from artexpot.storage import Store

        print(render(Store().recent(MAX_EVENTS)))
    else:
        print(render(sys.stdin))
