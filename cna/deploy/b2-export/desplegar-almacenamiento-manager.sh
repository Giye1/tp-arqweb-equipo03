#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
source imagenes.env
export REDIS_IMAGE MINIO_IMAGE
[[ $(docker node inspect cna-node1 --format '{{.Status.State}}') == ready ]] || {
  echo 'VM-2 debe estar Ready y sus imagenes/volumenes preparados.' >&2; exit 1;
}
docker network inspect cna_backend >/dev/null
for secret in export_redis_password minio_root_password; do
  if ! docker secret inspect "cna_$secret" >/dev/null 2>&1; then
    openssl rand -hex 32 | docker secret create "cna_$secret" - >/dev/null
  fi
done
if ! docker secret inspect cna_minio_root_user >/dev/null 2>&1; then
  printf 'cnaadmin' | docker secret create cna_minio_root_user - >/dev/null
fi
docker stack deploy --resolve-image never -c almacenamiento.yaml cna
printf '\nRedis y MinIO enviados a VM-2 con volumenes y secretos.\n'
printf 'No se publicaron puertos. API y worker de S3 pendientes.\n'
docker stack services cna
