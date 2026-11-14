#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
source build.env
source imagenes.env
[[ $(docker node inspect cna-node1 --format '{{.Status.State}}') == ready ]] || exit 1
for required in cna_export_redis_password cna_minio_root_user cna_minio_root_password \
  cna_bookstack_api_token cna_bookstack_export_token cna_nats_token; do
  docker secret inspect "$required" >/dev/null || {
    echo "Falta secreto requerido: $required" >&2; exit 1;
  }
done
docker config inspect cna_bookstack_ca_v1 >/dev/null
for name in export_api_key export_s3_secret_key; do
  if ! docker secret inspect "cna_$name" >/dev/null 2>&1; then
    openssl rand -hex 32 | docker secret create "cna_$name" - >/dev/null
  fi
done
if ! docker secret inspect cna_export_s3_access_key >/dev/null 2>&1; then
  { printf 'export'; openssl rand -hex 8; } | tr -d '\n' | docker secret create cna_export_s3_access_key - >/dev/null
fi
hash=$(sha256sum inicializar-minio.sh | cut -c1-12)
config="cna_export_minio_init_$hash"
docker config inspect "$config" >/dev/null 2>&1 || docker config create "$config" inicializar-minio.sh >/dev/null
job=cna_export_minio_init
if docker service inspect "$job" >/dev/null 2>&1; then docker service rm "$job" >/dev/null; fi
docker service create --detach=true --no-resolve-image --name "$job" \
  --constraint node.hostname==cna-node1 --restart-condition none --network cna_backend \
  --secret source=cna_minio_root_user,target=minio_root_user \
  --secret source=cna_minio_root_password,target=minio_root_password \
  --secret source=cna_export_s3_access_key,target=export_s3_access_key \
  --secret source=cna_export_s3_secret_key,target=export_s3_secret_key \
  --mount type=bind,source=/var/lib/cna-port-filter/export-ready.json,target=/export-filter.json,readonly \
  --config "source=$config,target=/initialize.sh,mode=0444" \
  --read-only --mount type=tmpfs,destination=/tmp,tmpfs-size=8388608 \
  --env GOMEMLIMIT=192MiB --env GOMAXPROCS=2 \
  --limit-memory 256M --limit-cpu 0.25 --entrypoint /bin/sh "$MC_IMAGE" /initialize.sh >/dev/null
completed=false
for ((attempt=0;attempt<60;attempt++)); do
  task=$(docker service ps "$job" --no-trunc --format '{{.ID}}' | head -n1)
  if [[ -n $task ]]; then
    state=$(docker inspect --type task "$task" --format '{{.Status.State}}')
    case $state in
      complete) completed=true; break ;;
      failed|rejected) docker service logs --raw "$job"; docker service ps --no-trunc "$job"; exit 1 ;;
    esac
  fi
  sleep 1
done
[[ $completed == true ]] || { echo 'Inicializacion de MinIO pendiente; revisar tarea.' >&2; exit 1; }
docker service logs --raw "$job"
# Sin publicar puertos: el filtro y las rutas del gateway se incorporan
# despues de verificar readiness de la API y del worker en la red interna.
for role in api worker; do
  service=cna_export
  limit=128M
  token=cna_bookstack_api_token
  if [[ $role == worker ]]; then
    service=cna_export_worker
    limit=192M
    token=cna_bookstack_export_token
  fi
  if docker service inspect "$service" >/dev/null 2>&1; then
    docker service update --detach=true --no-resolve-image --image "$EXPORT_IMAGE" "$service"
  else
    docker service create --detach=true --no-resolve-image --name "$service" \
      --label com.docker.stack.namespace=cna --constraint node.hostname==cna-node1 \
      --restart-condition any --network cna_backend --host bookstack.local:192.168.145.129 \
      --secret source=cna_export_api_key,target=export_api_key \
      --secret source=cna_export_redis_password,target=export_redis_password \
      --secret source=cna_export_s3_access_key,target=export_s3_access_key \
      --secret source=cna_export_s3_secret_key,target=export_s3_secret_key \
      --secret "source=$token,target=bookstack_token" \
      --secret source=cna_nats_token,target=nats_token \
      --config source=cna_bookstack_ca_v1,target=/run/configs/bookstack-ca.crt,mode=0444 \
      --env "EXPORT_ROLE=$role" --env SERVICE_API_KEY_FILE=/run/secrets/export_api_key \
      --env REDIS_HOST=export_redis --env REDIS_PASSWORD_FILE=/run/secrets/export_redis_password \
      --env NATS_URL=nats://nats:4222 --env NATS_TOKEN_FILE=/run/secrets/nats_token \
      --env BOOKSTACK_URL=https://bookstack.local --env BOOKSTACK_TOKEN_FILE=/run/secrets/bookstack_token \
      --env BOOKSTACK_CA_FILE=/run/configs/bookstack-ca.crt \
      --env S3_ENDPOINT=http://minio:9000 --env S3_PUBLIC_URL=https://api.bookstack.local \
      --env S3_BUCKET=exports --env S3_ACCESS_KEY_FILE=/run/secrets/export_s3_access_key \
      --env S3_SECRET_KEY_FILE=/run/secrets/export_s3_secret_key --env EXPORT_URL_TTL=60 \
      --read-only --mount type=tmpfs,destination=/tmp,tmpfs-size=8388608 \
      --limit-memory "$limit" --limit-cpu 0.50 "$EXPORT_IMAGE" >/dev/null
  fi
done
printf '\nS3 API y worker enviados a VM-2; datos en Redis y MinIO.\n'
docker stack services cna
printf 'Pendiente: readiness, gateway, ciclo curl F6-E6 y objeto en consola MinIO F6-E7.\n'
