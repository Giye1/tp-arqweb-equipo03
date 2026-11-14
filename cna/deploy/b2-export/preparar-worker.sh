#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")/../.."
source deploy/b2-export/build.env
docker build --pull --build-arg BUILD_COMMIT="$BUILD_COMMIT" \
  --tag "$EXPORT_IMAGE" -f services/export-svc/Dockerfile .
docker run --rm --network none --read-only --tmpfs /tmp "$EXPORT_IMAGE" \
  python -m unittest discover -s tests -v
printf '\nImagen API/worker S3 lista en VM-2: %s\n' "$EXPORT_IMAGE"
printf 'Pruebas Linux completadas. Pendiente credencial de exportacion y despliegue desde VM-1.\n'
