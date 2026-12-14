SHELL := /bin/bash
.DEFAULT_GOAL := help
.PHONY: help demo test test-image integration check up verify logs report down

help:
	@echo "make demo         Run the offline demo and write reports/demo.html"
	@echo "make up           Deploy and verify public HTTPS using .env"
	@echo "make verify       Check the configured host with certificate validation"
	@echo "make logs         Follow JSON events"
	@echo "make report       Write an offline snapshot to reports/activity.html"
	@echo "make down         Stop the stack and retain database and ACME data"
	@echo "make test         Run lint, format checks and unit tests in Docker"
	@echo "make integration  Exercise ACME with a private Pebble CA"
	@echo "make check        Run test, demo and integration"

test-image:
	docker build --target test -t artexpot:test .

demo: test-image
	@set -eu; umask 077; mkdir -p reports; file=$$(mktemp reports/demo.XXXXXX); \
	trap 'rm -f "$$file"' EXIT; \
	docker run --rm --network none artexpot:test python -m tests.demo > "$$file"; \
	mv "$$file" reports/demo.html
	@echo "Open reports/demo.html in your browser."

test: test-image
	docker run --rm --network none artexpot:test ruff check --no-cache .
	docker run --rm --network none artexpot:test ruff format --no-cache --check .
	docker run --rm --network none artexpot:test

integration:
	./tests/integration/run.sh

check: test demo integration

up:
	docker compose config --quiet
	@if ! docker compose config --services | grep -qx alerts; then docker compose --profile alerts stop alerts; fi
	docker compose up --build --detach --wait --wait-timeout 90
	$(MAKE) verify

verify:
	@set -eu; domain=$$(docker compose exec -T api printenv ARTEXPOT_HOST); \
	echo "Waiting for trusted HTTPS on $$domain ..."; \
	for i in {1..30}; do \
		response=$$(curl -q -s --max-time 5 --max-filesize 4096 -w '%{http_code}' "https://$$domain/authorize") || response=; \
		if [[ "$$response" == *'"error":"invalid_request"'*400 ]]; then echo "Verified https://$$domain/authorize (HTTP 400)"; exit 0; fi; \
		sleep 3; \
	done; echo 'HTTPS check failed. Inspect docker compose logs traefik and docs/operations.md.' >&2; exit 1

logs:
	@docker compose logs --tail 100 --follow --no-log-prefix --no-color api

report:
	@set -euo pipefail; umask 077; mkdir -p reports; file=$$(mktemp reports/activity.XXXXXX); \
	trap 'rm -f "$$file"' EXIT; \
	docker compose exec -T api python -m artexpot.report --database > "$$file"; \
	mv "$$file" reports/activity.html
	@echo "Open reports/activity.html privately."

down:
	docker compose --profile alerts down
