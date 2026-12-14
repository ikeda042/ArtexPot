"""Short, bounded timing and route histories. Signals describe behavior, never identity."""

import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

from cachetools import TTLCache

from artexpot.catalog import CATALOG, LEAVES
from artexpot.events import Signal

SESSION_IDLE = 300
CAPACITY = 10_000


@dataclass
class History:
    samples: deque[tuple[float, str]] = field(default_factory=lambda: deque(maxlen=32))
    notified: bool = False
    delayed: deque[bool] = field(default_factory=lambda: deque(maxlen=4))

    def observe(self, now: float, route: str) -> tuple[int, list[Signal], bool]:
        self.samples.append((now, route))
        recent = sum(now - stamp <= 2 for stamp, _ in self.samples)
        signals: list[Signal] = []
        if recent >= 5:
            signals.append("burst")
        last = list(self.samples)[-5:]
        # A regular client retry interval can be caused by our own tarpit.
        if len(last) == 5 and not any(self.delayed):
            gaps = [b[0] - a[0] for a, b in pairwise(last)]
            if min(gaps) >= 0.1 and max(gaps) <= 5 and max(gaps) <= min(gaps) * 1.15:
                signals.append("regular_timing")
        if len(last) >= 3 and now - last[-3][0] <= 3:
            first, second, third = [sample[1] for sample in last[-3:]]
            if (
                first in CATALOG
                and second in CATALOG
                and third in CATALOG.keys() | LEAVES
                and second.rpartition("/")[0] == first
                and third.rpartition("/")[0] == second
            ):
                signals.append("route_sequence")
        notify = len(signals) >= 2 and not self.notified
        self.notified |= notify
        return recent, signals, notify


class Activity:
    def __init__(self, clock: Callable[[], float] = time.monotonic, capacity: int = CAPACITY):
        self.clock = clock
        self.sessions: TTLCache[str, str] = TTLCache(capacity, SESSION_IDLE, timer=clock)
        self.histories: TTLCache[str, History] = TTLCache(capacity, SESSION_IDLE, timer=clock)

    def session(self, source: str) -> str:
        session = self.sessions.get(source) or secrets.token_hex(8)
        self.sessions[source] = session
        return session

    def history(self, session: str) -> History:
        history = self.histories.get(session) or History()
        self.histories[session] = history
        return history
