"""Mint and recognize decoys without decoding any client-supplied JWT."""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

import jwt
from cachetools import TTLCache
from sqlalchemy import Connection, insert, select, update

from artexpot.activity import CAPACITY
from artexpot.config import Settings
from artexpot.storage import tokens

ATTEMPT_WINDOW = 300
TOKEN_LIFETIME = 900


@dataclass(frozen=True)
class Canary:
    token_id: str
    issued_to: str
    session_id: str
    uses: int = 0
    first_change: bool = False


class Trap:
    def __init__(
        self,
        settings: Settings,
        source_key: bytes,
        *,
        clock: Callable[[], float] = time.monotonic,
        capacity: int = CAPACITY,
    ) -> None:
        self.settings = settings
        self._source_key = source_key
        self._signing_key = secrets.token_bytes(32)
        self._attempts: TTLCache[str, int] = TTLCache(capacity, ATTEMPT_WINDOW, timer=clock)

    def source_id(self, address: str, agent: str) -> str:
        material = f"{self.settings.host}\0{address}\0{agent[:256]}".encode()
        return hmac.new(self._source_key, material, "sha256").hexdigest()[:16]

    def attempt(self, db: Connection, source: str, session: str) -> tuple[str, Canary] | None:
        if not self.settings.issue_after:
            return None
        count = self._attempts.get(session, 0) + 1
        if count < self.settings.issue_after:
            self._attempts[session] = count
            return None
        self._attempts.pop(session, None)
        now = int(time.time())
        canary = Canary(secrets.token_hex(8), source, session)
        token = jwt.encode(
            {
                "iss": f"https://{self.settings.host}",
                "aud": "urn:artexpot:decoy",
                "sub": "service",
                "scope": "profile:read",
                "iat": now,
                "exp": now + TOKEN_LIFETIME,
                "jti": canary.token_id,
                "sid": session,
            },
            self._signing_key,
            algorithm="HS256",
        )
        db.execute(
            insert(tokens).values(
                digest=self.digest(token),
                token_id=canary.token_id,
                issued_to=source,
                session_id=session,
                expires=now + TOKEN_LIFETIME,
                uses=0,
                changed=False,
            )
        )
        return token, canary

    def digest(self, token: str) -> bytes:
        return hashlib.sha256(f"{self.settings.host}\0{token}".encode()).digest()

    def match(self, db: Connection, authorization: str, source: str) -> Canary | None:
        if not authorization or len(authorization) > 1024:
            return None
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() != "bearer" or not value:
            return None
        row = db.execute(
            select(tokens).where(tokens.c.digest == self.digest(value.strip())).with_for_update()
        ).first()
        if not row or row.expires <= int(time.time()):
            return None
        different = source != row.issued_to
        db.execute(
            update(tokens)
            .where(tokens.c.id == row.id)
            .values(
                uses=row.uses + 1,
                changed=row.changed or different,
            )
        )
        return Canary(
            row.token_id, row.issued_to, row.session_id, row.uses + 1, different and not row.changed
        )
