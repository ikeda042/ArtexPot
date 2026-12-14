# Contributing to ArtexPot

Good first contributions include improving a troubleshooting step, adding a regression test for request handling, and making keyboard navigation in the offline report easier.

## Run the checks

With Docker Engine 25+, Compose v2.24.4+, Bash, Make and OpenSSL 1.1.1+ installed, run the same checks as CI.

```sh
make check
```

| Target | What it covers |
| --- | --- |
| `make test` | Ruff lint and formatting, pytest in an isolated container |
| `make demo` | In-process FastAPI requests, issuance and reuse assertions, an offline HTML report |
| `make integration` | Traefik, Pebble HTTP-01, Host routing, proxy limits, spoofed headers, MariaDB persistence after container replacement, two mock HTTPS receivers and event export |

The integration test creates its own Compose project, certificates and internal networks. It uses no public domain or published ports. Image pulls and builds require internet access on a cold cache. Test certificates are ephemeral and belong only in the test project.

For a faster local Python loop, use [uv](https://docs.astral.sh/uv/) with Python 3.13 or 3.14.

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

Update `uv.lock` with `uv lock` after dependency changes. Keep the runtime image free of test-only dependencies.

## Where to change things

- `artexpot/app.py` handles the HTTP responses. `artexpot/trap.py` owns token generation and exact digest matching. `artexpot/activity.py` tracks session behavior and `artexpot/catalog.py` defines the fictional API tree.
- `artexpot/storage.py` defines the shared MariaDB and in-memory test schema. Exercise storage changes against both dialects. The isolated notification worker lives in `artexpot/alerts.py`.
- `artexpot/events.py` defines the allowlist shared by event emission and report ingestion. Document schema changes in `docs/events.md`.
- `artexpot/report.py` and `artexpot/report.html` generate a single file with no external requests. Test both a narrow and a wide browser window. Check token selection, search, filters, pagination and JSON export. Capture README previews using only the synthetic demo.
- `compose.yaml` and `deploy/routes.yml` form the public edge. Update the private ACME test for changes to routing or TLS.

## Pull requests

Describe the user-visible change and how you tested it. Include a regression test for a bug fix. Use only synthetic fixtures, preserve bounded resource use and keep detection server-side. Keep operator webhooks separate from the request handler. Avoid collecting credentials or introducing client-side instructions into API responses.

For a vulnerability, follow [SECURITY.md](SECURITY.md). Contributions are released under the [MIT license](LICENSE).
