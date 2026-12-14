# Event reference

Each handled API request writes a versioned event to MariaDB in the same transaction as any token change. After commit, the application prints the JSON line and sleeps for the planned delay. A database failure returns 503. A client disconnect can make observed latency differ from the recorded delay.

## A token's journey

These synthetic events show the same token returning from a different source. Match `token_id` for the exact credential and `session_id` for its broader history. Compare `source` with `issued_to` to identify a change.

```json
{"v":1,"ts":"2026-12-14T10:10:00Z","event":"token_issued","session_id":"5854b3d81ea2a8b0","source":"1be8d501e693a728","method":"POST","route":"/oauth2/token","status":200,"delay_ms":0,"token_id":"6cd9d162f83c9362","issued_to":"1be8d501e693a728","uses":0,"recent_count":3,"signals":[],"alerts":[]}
{"v":1,"ts":"2026-12-14T10:10:01Z","event":"token_reused","session_id":"5854b3d81ea2a8b0","source":"8071a7d6c5463509","method":"GET","route":"/api/v1/me","status":401,"delay_ms":250,"token_id":"6cd9d162f83c9362","issued_to":"1be8d501e693a728","uses":1,"recent_count":4,"signals":[],"alerts":["first_reuse","source_changed"]}
```

| Field | Meaning |
| --- | --- |
| `v`, `ts` | Schema version and UTC timestamp |
| `event` | Event name from the routing table or `token_reused` |
| `source` | First 16 hex digits of an HMAC-SHA256 over host, observed peer IP and up to 256 user-agent characters |
| `session_id` | Random 16-digit hexadecimal ID assigned to an active source or recovered from the token record |
| `method`, `route` | HTTP method and known route, or `other` for unrecognized paths |
| `status`, `delay_ms` | HTTP status and planned response delay in milliseconds |
| `recent_count` | Requests in the last two seconds, including this one, limited to 32 |
| `signals`, `alerts` | Observed behaviors and alert reasons. Alerts record eligibility even if webhooks are disabled or delivery fails. |
| `token_id` | Random 16-digit hexadecimal JWT ID |
| `issued_to` | Original source ID |
| `uses` | Zero at issuance, incremented on each matching presentation |

The last three fields appear only on token events. The report accepts older v1 log records without session and signal fields. A snapshot can show a reuse even if issuance falls outside the selected window. JSON export includes **all** events in the snapshot, including rows hidden by a filter.

## Routing

| Path | Response without a recognized decoy bearer token |
| --- | --- |
| `/oauth2/token`, `/oauth/token`, `/token` | `auth_rejected` (401). Every Nth POST per active session emits `token_issued` (200). |
| `/oauth2/authorize`, `/oauth/authorize`, `/authorize` | `auth_rejected` (400) |
| `/api` → `/api/v1` → `/api/v1/projects` → `/api/v1/projects/demo` | GET and HEAD return `catalog_view` (200) with fixed local links. Writes return `resource_denied` (401). |
| `/api/v1/projects/demo/keys`, `/api/v1/projects/demo/audit` | `resource_denied` (401). The project is fictional and contains no secrets. |
| `/oauth2/userinfo`, `/userinfo`, `/api/v1/me`, `/api/v1/users`, `/api/v1/admin` | `resource_denied` (401) |
| Other paths | `unmatched` (404) |

The handler supports GET, HEAD, POST, PUT, PATCH, DELETE and OPTIONS. It strips trailing slashes for matching and ignores query parameters. The internal health endpoint generates no event. Proxy rejections and unsupported methods can stop before the handler.

## Session correlation

1. A source gets a random session ID after five minutes of inactivity or on its first visit. Token aliases share an attempt counter that resets on issuance or after five idle minutes without another attempt.
2. Each new JWT uses a process-local HS256 key, a unique JWT ID, a session ID, a decoy audience and a 900-second lifetime. The database stores a host-scoped SHA-256 digest plus the token and session metadata.
3. Matching the exact bearer value takes precedence over the routing table. The API increments the use count under a row lock, records `token_reused` and returns 401. It attributes the event to the original session, even if the presenting source has changed.
4. Client-supplied claims are never decoded for detection. A modified, expired, evicted or foreign token falls through to ordinary route handling. Reuse never extends the lifetime. A client that changes networks without presenting the token cannot be linked this way.

Active histories and source-to-session mappings are local to one API worker and capped at 10,000 entries each. Restarting resets those mappings, timing histories and attempt counters. An existing token can still recover its original session ID and use count from MariaDB. Source IDs stay stable for the same host and database credential. NAT and shared user agents can group unrelated requests.

## Automation signals and adaptive delay

| Signal | Rule |
| --- | --- |
| `burst` | Five or more requests in two seconds |
| `regular_timing` | Four consecutive intervals of 100 ms to 5 s. The longest is at most 115% of the shortest. The four preceding responses must have had no planned delay. |
| `route_sequence` | Three consecutive requests descending the catalog one level at a time within three seconds |

Each history holds at most 32 observations. Two or more signals on one event trigger `automation` once per active history. `first_reuse` and `source_changed` fire once each per token, including across restarts. A single event can carry several reasons.

```text
steps = token uses on this request + max(0, recent_count - 4)
delay_ms = min(MAX_DELAY_MS, DELAY_STEP_MS × steps)
```

A request without a matching token contributes zero uses. The frequency component decreases as old samples leave the window. The API releases its database connection before the asynchronous delay.

## Triage

Review the session sequence and check for authorized scanners or teammates. Avoid automatic blocking or personal attribution based solely on these events. To follow changes of source with [jq](https://jqlang.org/), use the following command.

```sh
make logs | jq -Rrc --unbuffered 'fromjson? | select(.event == "token_reused" and .source != .issued_to)'
```

For other consumers, ignore non-JSON process diagnostics and accept additional fields. The [event model](../artexpot/events.py) is the canonical schema.
