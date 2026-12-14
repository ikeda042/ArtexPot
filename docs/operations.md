# VPS operations

## Prepare a dedicated host

1. Choose a hostname you control outside the cookie scope and trust boundaries of real applications. Use a separate domain when production cookies cover all subdomains.
2. Point the A record at the VPS. Publish an AAAA record only if IPv6 reaches the same machine on both ports. Use direct DNS without a CDN, upstream proxy or load balancer for this configuration.
3. Allow public TCP 80 and 443 in the provider firewall and on the host. Leave port 80 reachable for [HTTP-01 validation and renewal](https://doc.traefik.io/traefik/reference/install-configuration/tls/certificate-resolvers/acme/). Traefik needs DNS and outbound HTTPS. Restrict administrative access to trusted networks.
4. Install [Docker Engine and the Compose plugin](https://docs.docker.com/engine/install/), Bash, Make, Git and curl. Use Engine 25+ and Compose v2.24.4+ with Linux containers. Verify that the two host ports are free.

## Configuration

Copy `.env.example` to `.env`, restrict it to the owner with `chmod 600 .env`, and set the first two values. Keep the same Compose project name and directory between deployments. Use a separate project and volumes for each host.

| Variable | Default | Behavior |
| --- | --- | --- |
| `HOST` | Required | Lowercase ASCII DNS name such as `auth.example.org`. Omit scheme, port, wildcard, path and trailing dot. |
| `ACME_EMAIL` | Required | ACME registration contact |
| `ISSUE_AFTER` | `3` | Token POST count per active session, from 1 to 100. Zero disables new issuance. |
| `DELAY_STEP_MS` | `250` | Increment per reuse and burst step, from 0 to 5,000 ms |
| `MAX_DELAY_MS` | `1500` | Delay ceiling, from 0 to 5,000 ms. Zero preserves detection without delays. |
| `RETENTION_DAYS` | `7` | Database event retention, 1 to 90 days. The row limit may shorten this period. |
| `COMPOSE_PROFILES` | Unset | Set to `alerts` to start the notification worker. |
| `SLACK_WEBHOOK_URL` | Unset | Slack incoming webhook secret |
| `DISCORD_WEBHOOK_URL` | Unset | Discord incoming webhook secret |

Exported shell variables take precedence over `.env`. The following commands validate the configuration and show only the host before deploying. Avoid sharing the full resolved configuration because it can contain webhook credentials.

```sh
docker compose config --quiet
docker compose config | grep ARTEXPOT_HOST
make up
```

`make up` builds the runtime, starts services and waits for health checks. It then requests `https://HOST/authorize` using the host's certificate trust store. Each successful check adds an `auth_rejected` event. The command leaves the stack running for inspection if the final check times out.

## Network boundary

```text
Internet ── 80 / 443 ──▶ Traefik ── private bridge ──▶ FastAPI
                                                         │
                                                 private data bridge
                                                         │
                            offline report ◀───────── MariaDB
                                                         │
                                                optional alert worker
                                                         │
                                                Slack and/or Discord
```

- Only Traefik publishes ports. The [file provider](../deploy/routes.yml) routes the configured host to FastAPI. No container mounts the Docker socket. The API runs as UID 10001 with a read-only filesystem and no public network.
- Traefik is the only trusted proxy and uses the default [forwarded-header trust policy](https://doc.traefik.io/traefik/reference/install-configuration/entrypoints/#forwarded-headers). Uvicorn proxy rewriting is disabled. The API reads the rightmost forwarded address. Keep the internal bridges private and do not attach unrelated workloads.
- The HTTPS route has a 16 KiB body limit, 64-request concurrency ceiling and a [rate limit](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/ratelimit/) of five requests per second with a burst of 20. Proxy limits can reject traffic before event generation. They cannot absorb a volumetric attack.
- Keep one API worker and replica. It serializes short database transactions through a one-connection pool off the event loop, then releases the connection before sleeping. Local attempt counters and timing histories are worker-specific.
- FastAPI's schema and interactive docs, Uvicorn access logs, Traefik access logs and the Traefik dashboard are disabled. The API health check also verifies database connectivity.

## MariaDB and retention

The deployment uses MariaDB 11.8 on a private bridge without a published database port. The [startup script](../deploy/start-db.sh) generates two random credentials and supplies them to the [official entrypoint](https://mariadb.com/docs/server/server-management/automated-mariadb-deployment-and-administration/docker-and-mariadb/mariadb-server-docker-official-image-environment-variables) using files. Only the database mounts the root credential. FastAPI and the optional worker have a read-only mount for the dedicated database user's password.

The API creates the schema on first start. A sweep runs on startup and every minute.

| Data | Storage and lifetime |
| --- | --- |
| `events` | Validated JSON in MariaDB. Sweeps remove expired rows and retain up to the latest 100,000 ID positions. |
| `canaries` | Host-scoped token digests, issuance source, session ID, expiry and reuse state. Recognition stops after 900 seconds. Sweeps remove expired rows and keep at most 10,000 ID positions. |
| `alert_cursors` | Last handled event ID per provider. Persists across worker restarts. |
| Active sessions, cadence history and attempt counters | Bounded memory. Reset on API restart. A matching unexpired token recovers its own session ID from MariaDB. |
| Docker logs | Independent size-based rotation, three 10 MB files per service. Database cleanup does not delete logs, backups or exported reports. |

An unavailable database causes a failed health check or a 503 response. The API never silently falls back to a volatile database in Compose. Reducing retention deletes older events at the next sweep. Save a report first if you need it.

## Notifications

1. Create a [Slack incoming webhook](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) or a [Discord webhook](https://docs.discord.com/developers/resources/webhook) for a private channel you control.
2. Add `COMPOSE_PROFILES=alerts` to `.env`. Paste the actual URL into `SLACK_WEBHOOK_URL` or `DISCORD_WEBHOOK_URL`. Set both for two destinations. Standard HTTPS URLs at `hooks.slack.com/services/…` and `discord.com/api/webhooks/…` are accepted. Query parameters and redirects are unsupported.
3. Run `make up` and check `docker compose ps` and `docker compose logs --tail 20 alerts`. Worker health measures its polling loop and database access. There is no automatic test message to a real channel.

Only the worker receives webhook URLs. It polls MariaDB once per loop with a one-second pause, reading at most one eligible event per provider per iteration. The first use of each provider starts at the latest event, so enabling notifications does not export prior history. An existing cursor can resume events from the last five minutes.

A notification includes hostname, timestamp, reasons, method, fixed route label, status, session and token IDs, and behavior signals. It excludes the bearer value and source ID. Multiple reasons in one event are combined. Three types of alert are available.

- **First reuse** fires on the first presentation of each issued token.
- **Source changed** fires once per token when the current source ID differs from the original one.
- **Automation** fires when multiple [behavior signals](events.md#automation-signals-and-adaptive-delay) coincide, once per active session history.

The worker verifies TLS, uses a three-second socket timeout and retries transient failures up to three attempts per event per running worker, respecting integer `Retry-After` values. Permanent failures and exhausted retries are logged without the URL or response body. Delivery is best effort. A restart between delivery and the cursor commit can duplicate a message. A backlog older than five minutes is skipped. The report's **Alerts** filter shows qualifying events, independently of delivery.

To disable notifications, remove the profile and webhook values from `.env` and run `make up`. To remove the worker container and its environment immediately, run `docker compose --profile alerts rm --stop --force alerts`. Revoke a leaked URL at the provider. The integration suite uses an isolated HTTPS receiver with synthetic credentials.

## Reports and backups

`make logs` tails the latest 100 API log lines and follows new events. `make report` reads up to 5,000 events directly from MariaDB and replaces `reports/activity.html`. Copy the snapshot to a trusted workstation and open it locally.

```sh
# Run on the workstation, adjusting the user, server and checkout path
scp user@your-vps:ArtexPot/reports/activity.html ./activity.html
```

To render previously saved JSON lines, pipe them to `docker compose exec -T api python -m artexpot.report` and redirect the output to a private HTML file. Logs and reports can still be sensitive even with pseudonymous identifiers.

`make down` removes containers and their logs while retaining the **database**, **client**, **admin** and **certificates** volumes. Preserve all four together in access-controlled, encrypted backups. Use a consistent snapshot with the stack stopped. The certificate volume contains ACME account data and private keys in `/acme/acme.json` with mode 0600. Avoid `docker compose down -v` on a deployment because it removes the volumes. A missing credential volume for an existing database causes startup to stop to prevent mismatched credentials.

## Updates

For an upgrade from v0.1.0, export old logs before replacing the API. Old in-memory tokens cannot be recovered. The new database starts empty. There is no automatic import of earlier reports.

Review changes, preserve a snapshot if needed and fast-forward the checkout. Recreate Traefik after changing its mounted routes because live reload is disabled.

```sh
make report
git pull --ff-only
make up
docker compose up --force-recreate --no-deps --detach --wait traefik
make verify
```

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Compose rejects configuration | Verify required settings, Compose version and any exported overrides. |
| API or database unhealthy | Run `docker compose logs --tail 50 db api`. Check storage space, matching volumes, hostname and numerical settings. |
| Certificate verification fails | Inspect `docker compose logs --tail 100 traefik`. Check A, AAAA and CAA records, system clock, port 80, outbound HTTPS and storage. |
| HTTPS works elsewhere but `make verify` fails | Check whether the VPS can reach its own public address. Run `curl -i https://YOUR-HOST/authorize` from a trusted machine. Expect 400 with `invalid_request`. |
| Root returns 404 | Expected. Start at `/api` for the fictional catalog. The report is an offline file. |
| No reuses | Check the issuance threshold, source stability, token age, proxy limits and whether the client presents the issued bearer token. |
| No notifications | Confirm the profile, worker health, exact webhook URL format, outbound HTTPS and event eligibility after initial activation. |

Run `make integration` for a private test with [Pebble](https://github.com/letsencrypt/pebble), MariaDB and local HTTPS webhook fixtures. It uses separate internal networks, ephemeral keys and no published ports. Never install test roots in the system trust store.
