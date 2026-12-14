# Security policy

## Reporting a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/ikeda042/ArtexPot/security/advisories/new) if available. If private reporting is unavailable, open an issue asking the maintainers for a private channel. Keep the vulnerability details private.

Include the affected commit, deployment topology, impact and a minimal reproduction on an isolated instance you own. Use synthetic data. Omit private keys, ACME account data, live reports, access tokens, real domains, IP addresses and credentials. Security fixes target the latest code on `main`.

## Intended deployment

ArtexPot is a defensive sensor for infrastructure you control. The supported layout is a single Traefik instance in front of one isolated FastAPI process with a private MariaDB database and an optional notification worker. The [operations guide](docs/operations.md) describes the trust boundary.

- Use a dedicated domain and host. Never connect this service to real authentication infrastructure or configure another service to trust its issuer, audience or signing key.
- Keep the API, health endpoints, Docker daemon and reports private. Review any change to proxy behavior, logging, firewall rules or container networks.
- The API groups observations using keyed source identifiers that remain stable across restarts. Its [event fields](docs/events.md) exclude raw request secrets in line with [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html#data-to-exclude). External infrastructure and error diagnostics have separate retention and privacy properties.
- Protect all four persistent volumes and the local environment file. The worker holds an application database credential and can send alert metadata to configured providers. Use a trusted private channel. Never pass a destination supplied by a request to the worker.
- Minimize retention, restrict access and follow the rules applicable to your deployment. A decoy token returning cannot establish malicious intent or identify a person.
- The service provides no protection for another API. Keep authorization, signature verification and rate controls on real services independently.
