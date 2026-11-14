#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")"
source build.env
[[ $(docker node inspect cna-node1 --format '{{.Status.State}}') == ready ]] || { echo 'VM-2 no esta Ready.' >&2; exit 1; }
for required in cna_minio_root_user cna_minio_root_password cna_nats_token cna_bookstack_api_token; do
  docker secret inspect "$required" >/dev/null
done
docker config inspect cna_bookstack_ca_v1 >/dev/null
for name in media_api_key media_s3_secret_key; do
  if ! docker secret inspect "cna_$name" >/dev/null 2>&1; then
    openssl rand -hex 32 | docker secret create "cna_$name" - >/dev/null
  fi
done
if ! docker secret inspect cna_media_s3_access_key >/dev/null 2>&1; then
  { printf 'media'; openssl rand -hex 8; } | tr -d '\n' | docker secret create cna_media_s3_access_key - >/dev/null
fi
hash=$(sha256sum inicializar-minio.sh | cut -c1-12)
config="cna_media_minio_init_$hash"
docker config inspect "$config" >/dev/null 2>&1 || docker config create "$config" inicializar-minio.sh >/dev/null
job=cna_media_minio_init
if docker service inspect "$job" >/dev/null 2>&1; then docker service rm "$job" >/dev/null; fi
docker service create --detach=true --no-resolve-image --name "$job" \
  --constraint node.hostname==cna-node1 --restart-condition none --network cna_backend \
  --secret source=cna_minio_root_user,target=minio_root_user \
  --secret source=cna_minio_root_password,target=minio_root_password \
  --secret source=cna_media_s3_access_key,target=media_s3_access_key \
  --secret source=cna_media_s3_secret_key,target=media_s3_secret_key \
  --mount type=bind,source=/var/lib/cna-port-filter/media-ready.json,target=/media-filter.json,readonly \
  --config "source=$config,target=/initialize.sh,mode=0444" \
  --read-only --mount type=tmpfs,destination=/tmp,tmpfs-size=8388608 \
  --env GOMEMLIMIT=192MiB --env GOMAXPROCS=2 --limit-memory 256M --limit-cpu 0.25 \
  --entrypoint /bin/sh cna-minio-client:2025.08.13 /initialize.sh >/dev/null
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
[[ $completed == true ]] || { echo 'Inicializacion MinIO pendiente; revisar tarea.' >&2; exit 1; }
docker service logs --raw "$job"
if docker service inspect cna_media >/dev/null 2>&1; then
  docker service update --detach=false --no-resolve-image --image "$MEDIA_IMAGE" cna_media
else
  docker service create --detach=true --no-resolve-image --name cna_media \
    --label com.docker.stack.namespace=cna --constraint node.hostname==cna-node1 \
    --restart-condition any --network cna_backend --host bookstack.local:192.168.145.129 \
    --publish published=8084,target=8000,protocol=tcp,mode=host \
    --secret source=cna_media_api_key,target=media_api_key \
    --secret source=cna_media_s3_access_key,target=media_s3_access_key \
    --secret source=cna_media_s3_secret_key,target=media_s3_secret_key \
    --secret source=cna_nats_token,target=nats_token \
    --secret source=cna_bookstack_api_token,target=bookstack_token \
    --config source=cna_bookstack_ca_v1,target=/run/configs/bookstack-ca.crt,mode=0444 \
    --env SERVICE_API_KEY_FILE=/run/secrets/media_api_key --env NATS_URL=nats://nats:4222 \
    --env NATS_TOKEN_FILE=/run/secrets/nats_token --env S3_ENDPOINT=http://minio:9000 --env S3_BUCKET=media \
    --env S3_ACCESS_KEY_FILE=/run/secrets/media_s3_access_key --env S3_SECRET_KEY_FILE=/run/secrets/media_s3_secret_key \
    --env BOOKSTACK_URL=https://bookstack.local --env BOOKSTACK_TOKEN_FILE=/run/secrets/bookstack_token \
    --env BOOKSTACK_CA_FILE=/run/configs/bookstack-ca.crt \
    --read-only --mount type=tmpfs,destination=/tmp,tmpfs-size=33554432 \
    --limit-memory 320M --limit-cpu 0.50 "$MEDIA_IMAGE" >/dev/null
fi
printf 'Esperando readyz de S4...\n'
ready=false
for ((attempt=0;attempt<60;attempt++)); do
  if curl -fsS --connect-timeout 2 --max-time 5 http://192.168.145.130:8084/readyz >/dev/null; then ready=true; break; fi
  sleep 1
done
[[ $ready == true ]] || { docker service logs --tail 20 cna_media; echo 'S4 no esta listo.' >&2; exit 1; }
bash ../b5-gateway/instalar-gateway-vm1.sh
status=000
for ((attempt=0;attempt<20;attempt++)); do
  status=$(curl --cacert /etc/ssl/certs/bookstack.crt --resolve api.bookstack.local:443:127.0.0.1 \
    --connect-timeout 3 --max-time 5 -sS -o /dev/null -w '%{http_code}' \
    -X POST https://api.bookstack.local/v2/media) || status=000
  [[ $status == 401 ]] && break
  sleep 0.3
done
[[ $status == 401 ]] || { echo "Ruta de medios: HTTP $status; se esperaba 401 sin clave." >&2; exit 1; }
printf 'PASS: S4 listo y ruta por gateway protegida con autenticacion. Pendiente F6-E8 real.\n'
docker stack services cna
