import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from ipaddress import ip_address

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from artexpot.activity import Activity
from artexpot.catalog import CATALOG
from artexpot.config import Settings
from artexpot.events import (
    AUTH_ROUTES,
    METHODS,
    RESOURCE_ROUTES,
    ROUTES,
    TOKEN_ROUTES,
    Alert,
    Event,
)
from artexpot.storage import Store, record
from artexpot.trap import TOKEN_LIFETIME, Trap

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"}


def peer_address(request: Request, behind_traefik: bool) -> str:
    # Only enable on the private, single-proxy network. Uvicorn header rewriting is off.
    peer = request.client.host if request.client else "unknown"
    if behind_traefik:
        last = request.headers.get("x-forwarded-for", "").rsplit(",", 1)[-1].strip()
        try:
            return str(ip_address(last))
        except ValueError:
            pass
    return peer


class Sensor:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.trap = Trap(settings, store.source_key)
        self.activity = Activity()

    def handle(self, source: str, route: str, method: str, authorization: str):
        # Commit the event and digest together. Release the connection before any delay.
        with self.store.engine.begin() as db:
            response, event = self.decide(db, source, route, method, authorization)
            line = record(db, event)
        print(line, flush=True)
        return response, event.delay_ms

    def decide(self, db: Connection, source: str, route: str, method: str, authorization: str):
        headers = NO_STORE.copy()
        canary = self.trap.match(db, authorization, source)
        session = canary.session_id if canary else self.activity.session(source)
        history = self.activity.history(session)
        recent, signals, notify = history.observe(self.activity.clock(), route)
        alerts: list[Alert] = []
        if notify:
            alerts.append("automation")
        if canary:
            kind, status = "token_reused", 401
            if canary.uses == 1:
                alerts.append("first_reuse")
            if canary.first_change:
                alerts.append("source_changed")
            payload = {"error": "invalid_token", "error_description": "Access token rejected."}
        elif (
            route in TOKEN_ROUTES
            and method == "POST"
            and (issued := self.trap.attempt(db, source, session))
        ):
            token, canary = issued
            kind, status = "token_issued", 200
            payload = {"access_token": token, "token_type": "Bearer", "expires_in": TOKEN_LIFETIME}
        elif route in TOKEN_ROUTES:
            kind, status = "auth_rejected", 401
            payload = {
                "error": "invalid_client",
                "error_description": "Client authentication failed.",
            }
            headers["WWW-Authenticate"] = 'Basic realm="oauth"'
        elif route in AUTH_ROUTES:
            kind, status = "auth_rejected", 400
            payload = {
                "error": "invalid_request",
                "error_description": "Invalid authorization request.",
            }
        elif route in CATALOG and method in {"GET", "HEAD"}:
            kind, status = "catalog_view", 200
            payload = CATALOG[route]
        elif route in RESOURCE_ROUTES or route in CATALOG:
            kind, status = "resource_denied", 401
            payload = {"error": "invalid_token"}
        else:
            kind, status = "unmatched", 404
            payload = {"detail": "Not Found"}
        if status == 401:
            headers.setdefault("WWW-Authenticate", 'Bearer error="invalid_token"')

        steps = (canary.uses if canary else 0) + max(0, recent - 4)
        delay = min(self.settings.max_delay_ms, self.settings.delay_step_ms * steps)
        history.delayed.append(delay > 0)
        event = Event(
            v=1,
            ts=datetime.now(UTC),
            event=kind,
            source=source,
            session_id=session,
            method=method,
            route=route,
            status=status,
            delay_ms=delay,
            signals=signals,
            recent_count=recent,
            alerts=alerts,
            token_id=canary.token_id if canary else None,
            issued_to=canary.issued_to if canary else None,
            uses=canary.uses if canary else None,
        )
        return JSONResponse(payload, status_code=status, headers=headers), event


async def maintain(store: Store, days: int, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            try:
                await run_in_threadpool(store.prune, days)
            except SQLAlchemyError:
                print("Retention sweep failed. Retrying in 60 seconds.", flush=True)


def create_app(store: Store | None = None) -> FastAPI:
    settings = Settings.from_env()
    store = store or Store(memory=not settings.behind_traefik and not os.getenv("DB_HOST"))
    sensor = Sensor(settings, store)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await run_in_threadpool(store.initialize, settings.retention_days)
        stop = asyncio.Event()
        task = asyncio.create_task(maintain(store, settings.retention_days, stop))
        try:
            yield
        finally:
            stop.set()
            await task
            store.engine.dispose()

    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False, lifespan=lifespan
    )

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        return JSONResponse({"error": "temporarily_unavailable"}, status_code=503, headers=NO_STORE)

    @app.get("/healthz")
    def health() -> dict[str, bool]:
        store.ping()
        return {"ok": True}

    @app.api_route("/{path:path}", methods=METHODS)
    async def handle(request: Request) -> JSONResponse:
        source = sensor.trap.source_id(
            peer_address(request, settings.behind_traefik), request.headers.get("user-agent", "")
        )
        path = request.scope["path"].rstrip("/") or "/"
        route = path if path in ROUTES else "other"
        response, delay = await run_in_threadpool(
            sensor.handle, source, route, request.method, request.headers.get("authorization", "")
        )
        if delay:
            await asyncio.sleep(delay / 1000)
        return response

    return app
