#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo bash solo en VM-2 cna-node1.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")/../../.."
sha256sum --check SHA256SUMS
source cna/deploy/fase7/x5-build.env
echo "Nodo: $(hostnamectl --static)"
echo "X5: construir S1 con timeout, reintentos, circuito y limite de concurrencia."
docker build --pull=false --build-arg BUILD_COMMIT="$BUILD_COMMIT" --build-arg APP_VERSION=1.0.1 \
  --tag "$SEARCH_IMAGE" -f cna/services/search-svc/Dockerfile cna
docker run --rm --network none --read-only --tmpfs /tmp --memory 256m --cpus 0.5 \
  "$SEARCH_IMAGE" python -m unittest discover -s tests -v
printf '\nImagen X5 preparada en VM-2: %s\n' "$SEARCH_IMAGE"
echo 'Pruebas Linux completadas. No se actualizo el servicio ni se aplico latencia.'
echo 'Pendiente: actualizar S1 desde VM-1 y ejecutar X5 con tc netem.'
