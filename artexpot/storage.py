"""One transaction records a response and any change to its decoy token."""

import hmac
import os
import secrets
import time
from pathlib import Path

from sqlalchemy import (
    BINARY,
    URL,
    BigInteger,
    Boolean,
    Column,
    Connection,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    func,
    insert,
    select,
)
from sqlalchemy.pool import QueuePool

from artexpot.events import Event

TOKEN_LIMIT = 10_000
EVENT_LIMIT = 100_000
metadata = MetaData()
row_id = BigInteger().with_variant(Integer, "sqlite")

tokens = Table(
    "canaries",
    metadata,
    Column("id", row_id, primary_key=True),
    Column("digest", BINARY(32), unique=True, nullable=False),
    Column("token_id", String(16), nullable=False),
    Column("session_id", String(16), nullable=False),
    Column("issued_to", String(16), nullable=False),
    Column("expires", BigInteger, index=True, nullable=False),
    Column("uses", Integer, nullable=False),
    Column("changed", Boolean, nullable=False),
)
events = Table(
    "events",
    metadata,
    Column("id", row_id, primary_key=True),
    Column("recorded", BigInteger, index=True, nullable=False),
    Column("alert", Boolean, nullable=False),
    Column("body", Text, nullable=False),
    Index("ix_alert_id", "alert", "id"),
)
cursors = Table(
    "alert_cursors",
    metadata,
    Column("channel", String(16), primary_key=True),
    Column("last_id", BigInteger, nullable=False),
)


class Store:
    """The one-connection pool serializes access to one worker's session counters."""

    def __init__(self, *, memory: bool = False):
        opts = dict(poolclass=QueuePool, pool_size=1, max_overflow=0, pool_timeout=5)
        if memory:
            self.source_key = secrets.token_bytes(32)
            self.engine = create_engine(
                "sqlite://", connect_args={"check_same_thread": False}, **opts
            )
        else:
            password = Path(os.environ["DB_PASSWORD_FILE"]).read_text().strip()
            if len(password) < 32:
                raise ValueError("Invalid database secret")
            self.source_key = hmac.digest(password.encode(), b"artexpot/source/v1", "sha256")
            url = URL.create(
                "mysql+pymysql",
                username="artexpot",
                password=password,
                host=os.environ["DB_HOST"],
                database="artexpot",
            )
            self.engine = create_engine(
                url,
                pool_pre_ping=True,
                hide_parameters=True,
                connect_args={"connect_timeout": 3, "read_timeout": 5, "write_timeout": 5},
                **opts,
            )

    def initialize(self, retention: int) -> None:
        metadata.create_all(self.engine)
        self.prune(retention)

    def ping(self) -> None:
        with self.engine.connect() as db:
            db.execute(select(events.c.id).limit(1))

    def recent(self, limit: int) -> list[str]:
        with self.engine.connect() as db:
            rows = db.scalars(select(events.c.body).order_by(events.c.id.desc()).limit(limit))
            return list(rows)[::-1]

    def prune(self, retention: int) -> None:
        now = int(time.time())
        with self.engine.begin() as db:
            db.execute(delete(tokens).where(tokens.c.expires <= now))
            db.execute(delete(events).where(events.c.recorded <= now - retention * 86400))
            for table, limit in ((tokens, TOKEN_LIMIT), (events, EVENT_LIMIT)):
                last = db.scalar(select(func.max(table.c.id))) or 0
                if last > limit:
                    db.execute(delete(table).where(table.c.id <= last - limit))


def record(db: Connection, event: Event) -> str:
    body = event.model_dump_json(exclude_none=True)
    db.execute(
        insert(events).values(
            recorded=int(event.ts.timestamp()), alert=bool(event.alerts), body=body
        )
    )
    return body
