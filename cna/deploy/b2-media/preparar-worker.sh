#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")/../.."
source deploy/b2-media/build.env
docker build --pull --build-arg BUILD_COMMIT="$BUILD_COMMIT" --tag "$MEDIA_IMAGE" -f services/media-svc/Dockerfile .
docker run --rm --network none --read-only --tmpfs /tmp "$MEDIA_IMAGE" python -m unittest discover -s tests -v
bash deploy/b2-media/proteger-worker.sh
printf '\nImagen S4 lista en VM-2: %s\n' "$MEDIA_IMAGE"
printf 'Pruebas Linux completas y filtro privado preparado. Pendiente despliegue desde VM-1.\n'
