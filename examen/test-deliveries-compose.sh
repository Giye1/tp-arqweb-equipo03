#!/usr/bin/env bash
set -euo pipefail
set +x

cd "$(dirname "$0")"
test_python="${NOTIFY_TEST_PYTHON:-python3}"
"$test_python" -c 'import nats'
docker=(docker)
if [[ ${NOTIFY_DOCKER_SUDO:-0} == 1 ]]; then
    docker=(sudo -n docker)
fi
project="cna-notify-delivery-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
export NOTIFY_TEST_DB_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export NOTIFY_ENCRYPTION_KEY="$(python3 -c 'import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())')"
export NOTIFY_ALLOW_PRIVATE_TARGETS=1
export EXAMEN_TEST_ENVIRONMENT=docker_compose
results="${NOTIFY_RESULTS_DIR:-../resultados}"

diagnostics() {
    local output="$results/diagnosticos/$project"
    mkdir -p "$output"
    {
        printf 'Proyecto: %s\n' "$project"
        printf 'Puerto inicial de notify: %s\n' "${NOTIFY_BACKEND_URL:-no disponible}"
        "${compose[@]}" ps --all --format '{{.Service}} {{.State}} {{.Health}} {{.Ports}}'
        printf '\nPuerto actual de notify:\n'
        "${compose[@]}" port notify 8000
        printf '\nResolución de notify desde gateway:\n'
        "${compose[@]}" exec -T gateway getent hosts notify
    } 2>&1 | "$test_python" -B redact.py > "$output/estado.txt" || true
    "${compose[@]}" logs --no-color --timestamps --tail 300 2>&1 |
        "$test_python" -B redact.py > "$output/compose.log" || true
    printf 'Diagnósticos: %s\n' "$output" >&2
}

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [[ $compose_started == true ]]; then
        if (( status != 0 )); then
            diagnostics
        fi
        "${compose[@]}" down --volumes --timeout 5 >/dev/null
        local down_status=$?
        if (( status == 0 )); then
            status=$down_status
        fi
    fi
    rm -f -- "$env_file"
    local file_status=$?
    if (( status == 0 )); then
        status=$file_status
    fi
    exit "$status"
}

# Check access before creating the project or registering its cleanup.
"${docker[@]}" info --format '{{.ServerVersion}}' >/dev/null
env_file="$(mktemp "${TMPDIR:-/tmp}/cna-notify-compose.XXXXXXXX")"
compose_started=false
trap cleanup EXIT
chmod 600 "$env_file"
# Keep the exports for redaction, while Compose can read the same values across sudo.
printf '%s\n' "NOTIFY_TEST_DB_PASSWORD=$NOTIFY_TEST_DB_PASSWORD" \
    "NOTIFY_ENCRYPTION_KEY=$NOTIFY_ENCRYPTION_KEY" \
    "NOTIFY_ALLOW_PRIVATE_TARGETS=$NOTIFY_ALLOW_PRIVATE_TARGETS" > "$env_file"
compose=("${docker[@]}" compose --env-file "$env_file" -f compose.yaml -p "$project")
compose_command="$("$test_python" -c 'import shlex, sys; print(shlex.join(sys.argv[1:]))' "${compose[@]}")"
compose_started=true
printf 'Proyecto Compose: %s\n' "$project"
"${compose[@]}" up --build --wait --wait-timeout 120
export NOTIFY_GATEWAY_URL="http://$("${compose[@]}" port gateway 80)"
export NOTIFY_BACKEND_URL="http://$("${compose[@]}" port notify 8000)"
export NOTIFY_STUB_ADMIN_URL="http://$("${compose[@]}" port stubs 8090)"
export NOTIFY_STUB_TARGET_URL="http://stubs:8090"
export NOTIFY_TEST_NATS_URL="nats://$("${compose[@]}" port nats 4222)"
export NOTIFY_RESTART_COMMAND="$compose_command restart -t 2 notify"
export NOTIFY_LOG_COMMAND="$compose_command logs --no-color --no-log-prefix notify"
export NOTIFY_BACKEND_PORT_COMMAND="$compose_command port notify 8000"
status=0
"$test_python" -B junit.py "$results/gateway.xml" module test_gateway || status=1
"$test_python" -B junit.py "$results/deliveries.xml" module test_deliveries || status=1
exit "$status"
