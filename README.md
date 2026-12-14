# ArtexPot

**See what happens after a client receives a fake OAuth token.**

ArtexPot is a self-hosted API honeypot built with FastAPI, Traefik and MariaDB. Follow a decoy JWT from issuance to reuse, even when the next request arrives from a different network. Review the session in a private HTML report or get a Slack or Discord alert.

[Try the demo](#try-the-demo) · [Deploy to a VPS](#deploy-to-a-vps) · [Alerts](#slack-and-discord) · [Event reference](docs/events.md) · [Operations](docs/operations.md) · [Contribute](CONTRIBUTING.md)

![ArtexPot report with a decoy token issued and reused three times, including a burst and a change of source](docs/preview.png)

## Try the demo

With Docker, Bash and Make installed, run the following.

```sh
git clone https://github.com/ikeda042/ArtexPot.git
cd ArtexPot
make demo
```

Open **`reports/demo.html`** in a browser. After the initial build, the demo runs real FastAPI requests with container networking disabled and a disposable in-memory SQLite database. It needs no domain, webhook, local Python installation or running MariaDB server.

The demo produces **28 events across six sessions**. Select the first token and click **View session** to see the requests that preceded its issuance. Clear the filters and select **Route sequence** to see a different client exploring a fictional project catalog.

## What the sensor records

| Behavior | What you see |
| --- | --- |
| Repeated OAuth requests | The third POST issues a short-lived, session-specific honeytoken. Earlier attempts get 401. |
| Exact token returns | The response is 401. The event links the route, original session, current source and reuse count. |
| Source ID changes | The same token still links the requests. Its first changed source triggers an alert. |
| API exploration | A read-only tree under `/api` exposes a fictional project with protected key and audit routes. |
| Fast or regular requests | The report flags bursts, regular intervals and ordered traversal. Two simultaneous signals trigger one automation alert per active history. |
| Rapid requests or repeated reuse | Asynchronous response delays grow in 250 ms steps, capped at 1.5 seconds by default. |

MariaDB persists the event history, token digests, reuse counters and notification cursors. Restarting the API preserves recognition of unexpired tokens. [See the exact thresholds and detection limits](docs/events.md).

## Deploy to a VPS

Use a dedicated hostname you control. Point DNS directly at a dedicated VPS, allow inbound TCP **80 and 443**, and keep production services and session cookies away from this domain. Install Docker Engine 25+, Compose v2.24.4+, Bash, Make and curl.

In the checkout on the VPS, copy the sample configuration.

```sh
cp .env.example .env
chmod 600 .env
```

Edit `.env` to set your own hostname and ACME contact address.

```dotenv
HOST=auth.example.org
ACME_EMAIL=ops@example.org
```

```sh
make up
```

MariaDB credentials are generated locally at first boot. Traefik handles [Let's Encrypt HTTP-01 validation and renewal](https://doc.traefik.io/traefik/reference/install-configuration/tls/certificate-resolvers/acme/). The command checks trusted HTTPS and expects `400 invalid_request` from `/authorize`.

For a fresh deployment with plain Compose, use `docker compose up --build -d --wait`. Run `make verify` separately to check the public certificate. See [troubleshooting](docs/operations.md#troubleshooting) for DNS, storage and health checks.

## Reading the report

```sh
make logs      # Follow JSON events
make report    # Export up to 5,000 recent events from MariaDB
```

Copy `reports/activity.html` to a private workstation over SSH and open it directly. Filter by session, route, signal or alert, inspect the timeline and export JSON. The report runs offline with JavaScript enabled. There is no public dashboard.

## Slack and Discord

Optional alerts run in a separate container. Add `COMPOSE_PROFILES=alerts` to `.env` and configure `SLACK_WEBHOOK_URL`, `DISCORD_WEBHOOK_URL` or both. Run `make up` again. Keep webhook URLs private. [Alert setup, payloads and retry behavior](docs/operations.md#notifications) are documented in the operations guide.

## Safety and limits

- Only Traefik publishes ports. FastAPI and MariaDB have internal networks. No service mounts the Docker socket.
- Events use keyed source IDs and fixed route labels. They exclude raw IP addresses, arbitrary paths, query strings, user agents, cookies, credentials, request bodies and full tokens.
- A matching token shows that an issued value came back. Scanners and integration tests can produce the same signal. Source IDs and timing patterns cannot establish identity, intent or AI use.
- All decoys run on your server. No client instructions, external redirects to third parties, private-network probes or attempts to bypass VPNs are involved.

[Security policy](SECURITY.md) · [Configuration and retention](docs/operations.md) · [MIT license](LICENSE)
