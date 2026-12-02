#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
project="${NOTIFY_TEST_PROJECT:-cna-notify-r1-$(python3 -c 'import secrets; print(secrets.token_hex(5))')}"
export NOTIFY_TEST_DB_PASSWORD="${NOTIFY_TEST_DB_PASSWORD:-$(python3 -c 'import secrets; print(secrets.token_hex(24))')}"
export NOTIFY_ENCRYPTION_KEY="${NOTIFY_ENCRYPTION_KEY:-$(python3 -c 'import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())')}"
export NOTIFY_ALLOW_PRIVATE_TARGETS=1
compose=(docker compose -f compose.yaml -p "$project")

printf 'Proyecto Compose: %s\n' "$project"
"${compose[@]}" up --build --wait --wait-timeout 120
endpoint=$("${compose[@]}" port gateway 80)
NOTIFY_GATEWAY_URL="http://$endpoint" python3 -B test_gateway.py -v
