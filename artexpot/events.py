"""The only fields allowed in an event or offline report."""

from typing import Annotated, Literal, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from artexpot.catalog import CATALOG, LEAVES

TOKEN_ROUTES = {"/oauth2/token", "/oauth/token", "/token"}
AUTH_ROUTES = {"/oauth2/authorize", "/oauth/authorize", "/authorize"}
RESOURCE_ROUTES = LEAVES | {
    "/oauth2/userinfo",
    "/userinfo",
    "/api/v1/me",
    "/api/v1/users",
    "/api/v1/admin",
}
ROUTES = TOKEN_ROUTES | AUTH_ROUTES | RESOURCE_ROUTES | set(CATALOG)
Method = Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
METHODS = list(get_args(Method))
Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]


Signal = Literal["burst", "regular_timing", "route_sequence"]
Alert = Literal["first_reuse", "source_changed", "automation"]


class Event(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")

    v: Literal[1]
    ts: AwareDatetime
    event: Literal[
        "token_issued",
        "token_reused",
        "auth_rejected",
        "resource_denied",
        "catalog_view",
        "unmatched",
    ]
    source: Identifier
    method: Method
    route: str
    status: Literal[200, 400, 401, 404]
    delay_ms: int = Field(ge=0, le=5000)
    session_id: Identifier | None = None
    recent_count: int | None = Field(default=None, ge=1, le=32)
    signals: list[Signal] | None = None
    alerts: list[Alert] | None = None
    token_id: Identifier | None = None
    issued_to: Identifier | None = None
    uses: int | None = Field(default=None, ge=0)

    @field_validator("route")
    @classmethod
    def known_route(cls, value: str) -> str:
        if value not in ROUTES and value != "other":
            raise ValueError("Unknown route label")
        return value

    @model_validator(mode="after")
    def check_token_fields(self):
        if self.event in {"token_issued", "token_reused"}:
            if None in (self.token_id, self.issued_to, self.uses):
                raise ValueError("Missing token fields")
        elif any(value is not None for value in (self.token_id, self.issued_to, self.uses)):
            raise ValueError("Unexpected token fields")
        return self
