from __future__ import annotations

import os
import re
from dataclasses import dataclass

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"(?:{_LABEL}\.)+[a-z]([a-z0-9-]{{0,61}}[a-z0-9])?")


@dataclass(frozen=True)
class Settings:
    host: str = "localhost"
    behind_traefik: bool = False
    issue_after: int = 3
    delay_step_ms: int = 250
    max_delay_ms: int = 1500
    retention_days: int = 7

    def __post_init__(self) -> None:
        local = self.host == "localhost" and not self.behind_traefik
        if not local and (len(self.host) > 253 or not _DOMAIN.fullmatch(self.host)):
            raise ValueError("HOST must be one lowercase DNS name without a scheme or port")
        if not 1 <= self.retention_days <= 90:
            raise ValueError("RETENTION_DAYS must be between 1 and 90")
        if not 0 <= self.issue_after <= 100:
            raise ValueError("ISSUE_AFTER must be between 0 and 100")
        if not 0 <= self.delay_step_ms <= 5000 or not 0 <= self.max_delay_ms <= 5000:
            raise ValueError("DELAY_STEP_MS and MAX_DELAY_MS must be between 0 and 5000")

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            retention_days=int(os.getenv("RETENTION_DAYS", "7")),
            host=os.getenv("ARTEXPOT_HOST", "localhost"),
            behind_traefik=os.getenv("BEHIND_TRAEFIK") == "1",
            issue_after=int(os.getenv("ISSUE_AFTER", "3")),
            delay_step_ms=int(os.getenv("DELAY_STEP_MS", "250")),
            max_delay_ms=int(os.getenv("MAX_DELAY_MS", "1500")),
        )
