#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")/../../../.."
sha256sum --check --quiet SHA256SUMS
source cna/deploy/fase7/c3-observabilidad/trazas-build.env
available=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
free_disk=$(df --output=avail -k . | tail -1 | tr -d ' ')
(( available >= 524288 && free_disk >= 786432 )) || {
  echo 'Se requieren 512 MiB disponibles y 768 MiB libres antes de construir; no se borró nada.'; exit 1;
}
for definition in "audit-svc:$AUDIT_IMAGE" "event-bridge:$BRIDGE_IMAGE" "search-svc:$SEARCH_IMAGE"; do
  folder=${definition%%:*}
  image=${definition#*:}
  echo "Construyendo $image..."
  docker build --build-arg BUILD_COMMIT="$BUILD_COMMIT" --build-arg APP_VERSION=1.1.0 \
    -f "cna/services/$folder/Dockerfile" -t "$image" cna/
  echo "Ejecutando pruebas Linux de $folder (sin dependencias de producción)..."
  docker run --rm --network none --read-only --no-healthcheck --user 10001:10001 \
    --memory 192m --cpus .5 --tmpfs /tmp:rw,noexec,nosuid,size=32m \
    --entrypoint python "$image" -m unittest discover -s /app/tests -p 'test_*.py' -q
done
echo
echo 'Imágenes con SDK OpenTelemetry listas; no se actualizó ningún servicio:'
printf '%s\n' "$AUDIT_IMAGE" "$BRIDGE_IMAGE" "$SEARCH_IMAGE"
df -h /
echo 'Pendiente actualización controlada desde VM-1 y edición real F7-E11.'
