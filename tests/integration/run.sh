#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
LAB_DIR="$(mktemp -d)"
export LAB_DIR
export HOST=auth.example.test ACME_EMAIL=owner@example.test
export ISSUE_AFTER=3 DELAY_STEP_MS=5 MAX_DELAY_MS=10
compose() {
    docker compose --profile alerts --env-file /dev/null -p "artexpot-test-$$" \
        -f compose.yaml -f tests/integration/compose.yaml "$@"
}
cleanup() {
    if [ "$?" -ne 0 ]; then compose logs --tail 60 >&2 || true; fi
    compose --profile probe down --volumes --remove-orphans --rmi local
    rm -rf "$LAB_DIR"
}
trap cleanup EXIT
openssl req -x509 -nodes -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
    -keyout "$LAB_DIR/ca.key" -out "$LAB_DIR/ca.crt" -days 1 -subj "/CN=pebble" \
    -addext "subjectAltName=DNS:pebble,DNS:hooks.slack.com,DNS:discord.com" -addext "basicConstraints=critical,CA:TRUE"
chmod 644 "$LAB_DIR/ca.crt"
compose up --build --wait --wait-timeout 60
compose exec -T api python verify_db.py ready
first="$(compose run --no-deps --rm -T probe)"
test -n "$first"
test "$(compose exec -T traefik stat -c %a /acme/acme.json)" = 600
for service in db api traefik; do
    compose up --force-recreate --no-deps --wait --wait-timeout 60 "$service"
done
second="$(compose run --no-deps --rm -T probe)"
test "$first" = "$second"
echo "The certificate survived container replacement."
compose exec -T api python verify_db.py
for channel in slack discord; do
    for reason in "first reuse" "source changed" automation; do
        n=0
        until compose logs --no-log-prefix sink | grep -q "$channel $reason"; do
            n=$((n + 1))
            if [ "$n" -gt 15 ]; then echo "Missing $channel $reason" >&2; exit 1; fi
            sleep 1
        done
    done
done
echo "Both HTTPS webhook formats verified inside the private test network."
events="$(compose logs --no-log-prefix api)"
printf '%s\n' "$events" | grep -q '"event":"token_reused"'
if printf '%s\n' "$events" | grep -q 'private-marker'; then
    echo "Request data appeared in app logs" >&2
    exit 1
fi
compose exec -T api python -m artexpot.report --database > "$LAB_DIR/report.html"
grep -q '"event":"token_reused"' "$LAB_DIR/report.html"
echo "ACME, routing, decoy flow and offline report checks passed."
