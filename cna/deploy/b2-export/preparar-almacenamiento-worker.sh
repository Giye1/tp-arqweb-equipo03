#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
source imagenes.env
source binarios.env
printf 'Nodo: %s\n' "$(hostnamectl --static)"
printf 'B2.3: preparando Redis y MinIO para exportacion.\n'
docker pull "$REDIS_IMAGE"
# El registro Quay devolvio 401 para las imagenes MinIO. Se empaquetan
# binarios oficiales de GitHub con sus hashes publicados, sin compilarlos.
docker build --pull -f minio-binario.Dockerfile --tag "$MINIO_IMAGE" \
  --build-arg COMPONENT=minio --build-arg RELEASE="$MINIO_RELEASE" \
  --build-arg BINARY_URL="$MINIO_BINARY_URL" --build-arg BINARY_SHA256="$MINIO_SHA256" .
docker build --pull -f minio-binario.Dockerfile --tag "$MC_IMAGE" \
  --build-arg COMPONENT=mc --build-arg RELEASE="$MC_RELEASE" \
  --build-arg BINARY_URL="$MC_BINARY_URL" --build-arg BINARY_SHA256="$MC_SHA256" .
docker run --rm --network none "$MINIO_IMAGE" --version
docker run --rm --network none "$MC_IMAGE" --version
# Preparar los directorios de volúmenes con sus propietarios antes del
# arranque sin root. No borrar ni reemplazar datos de volúmenes existentes.
docker volume create cna_export_redis_data >/dev/null
docker volume create cna_minio_data >/dev/null
docker run --rm --network none --user 0 --entrypoint sh \
  --mount type=volume,source=cna_export_redis_data,target=/data \
  "$REDIS_IMAGE" -c 'chown redis:redis /data'
docker run --rm --network none --user 0 --entrypoint sh \
  --mount type=volume,source=cna_minio_data,target=/data \
  "$REDIS_IMAGE" -c 'chown 10001:10001 /data'
printf '\nImagenes y volumenes preparados en VM-2.\n'
printf 'No hay servicios nuevos publicados. S3 todavia no se declara implementado.\n'
docker image ls --format '{{.Repository}}:{{.Tag}} {{.Size}}' | grep -E '^(redis:7\.4\.6-alpine|cna-minio:2025\.09\.07|cna-minio-client:2025\.08\.13) '
