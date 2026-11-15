#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
[[ -f ../../../SOURCE-COMMIT.txt ]] || {
  echo 'Usar el paquete exportado desde Git con empaquetar.ps1; falta SOURCE-COMMIT.txt.' >&2; exit 1;
}
source_mode=$(cat ../../../SOURCE-MODE.txt)
[[ $source_mode == git || $source_mode == preparacion ]] || exit 1
if [[ $source_mode == git ]]; then
  echo "Fuente Git: $(cat ../../../SOURCE-COMMIT.txt)"
else
  echo 'PREPARACION sin commit: prueba tecnica; F6-E16 desde Git limpio aun pendiente.'
  echo "Commit base: $(cat ../../../SOURCE-COMMIT.txt)"
fi
[[ -f ../../../SOURCE-SHA256SUMS ]] || exit 1
(cd ../../.. && sha256sum --check --quiet SOURCE-SHA256SUMS)
[[ $(docker info --format '{{.Swarm.ControlAvailable}}') == true ]] || exit 1
[[ $(docker node inspect cna-node1 --format '{{.Status.State}}') == ready ]] || {
  echo 'Encender VM-2 y esperar Ready.' >&2; exit 1;
}
docker network inspect cna_backend >/dev/null
python3 render-stack.py > stack.json
observer_image=$(python3 -c 'import json; print(json.load(open("stack.json"))["services"]["audit"]["image"])')
python3 - <<'PY'
import json,subprocess
manifest=json.load(open('stack.json'))
for spec in manifest['secrets'].values():
    subprocess.run(['docker','secret','inspect','--format','{{.ID}}',spec['name']],
                   check=True,stdout=subprocess.DEVNULL)
subprocess.run(['docker','config','inspect','--format','{{.ID}}','cna_bookstack_ca_v1'],
               check=True,stdout=subprocess.DEVNULL)
print('Secretos externos y CA existentes: referencias verificadas; valores no leidos.')
PY
make_config() {
  local prefix=$1 file=$2 name
  name="cna_full_${prefix}_$(sha256sum "$file" | cut -c1-12)"
  docker config inspect "$name" >/dev/null 2>&1 || docker config create "$name" "$file" >/dev/null
  printf '%s' "$name"
}
export POSTGRES_INIT_CONFIG NATS_CONFIG_CONFIG NATS_START_CONFIG REDIS_START_CONFIG
POSTGRES_INIT_CONFIG=$(make_config postgres_init ../b2-audit/postgres-init.sh)
NATS_CONFIG_CONFIG=$(make_config nats_config ../b2-audit/nats.conf)
NATS_START_CONFIG=$(make_config nats_start ../b2-audit/nats-start.sh)
REDIS_START_CONFIG=$(make_config redis_start ../b2-export/redis-start.sh)
observer_config=$(make_config runtime verificar-runtime.py)
job=cna_revision_runtime
job_id=''
cleanup() {
  if [[ -n $job_id ]]; then docker service rm "$job_id" >/dev/null || true; fi
}
trap cleanup EXIT
observer() {
  # El observador temporal usa solo peticiones GET al socket Docker para
  # leer el estado real del worker. No forma parte de los microservicios.
  if docker service inspect "$job" >/dev/null 2>&1; then
    echo 'Hay una revision runtime previa; esperar o revisar antes de repetir.' >&2; return 1
  fi
  local extra=()
  if [[ ${1:-} == --audit ]]; then
    extra+=(--env VERIFY_AUDIT=1 --host api.bookstack.local:192.168.145.129
      --secret source=cna_audit_api_key,target=audit_api_key
      --config source=cna_bookstack_ca_v1,target=/run/configs/bookstack-ca.crt,mode=0444)
  fi
  job_id=$(docker service create --detach=true --no-resolve-image --name "$job" \
    --constraint node.hostname==cna-node1 --restart-condition none \
    --user 0:0 --read-only --limit-memory 128M --limit-cpu 0.25 \
    --mount type=bind,source=/var/run/docker.sock,target=/var/run/docker.sock,readonly \
    --mount type=bind,source=/var/lib/cna-port-filter,target=/filter,readonly \
    --config "source=$observer_config,target=/observe.py,mode=0444" \
    "${extra[@]}" \
    --entrypoint python "$observer_image" -u /observe.py)
  local complete=false task state
  for ((attempt=0;attempt<270;attempt++)); do
    task=$(docker service ps "$job_id" --no-trunc --format '{{.ID}}' | head -n1)
    if [[ -n $task ]]; then
      state=$(docker inspect --type task "$task" --format '{{.Status.State}}')
      case $state in
        complete) complete=true; break ;;
        failed|rejected) break ;;
      esac
    fi
    sleep 1
  done
  docker service logs --raw "$job_id" || true
  [[ $complete == true ]] || { docker service ps "$job_id" --no-trunc; return 1; }
  docker service rm "$job_id" >/dev/null
  job_id=''
}
echo 'Preflight: estado previo de los diez servicios y filtro privado preparado.'
observer
docker stack config -c stack.json >/dev/null
echo 'F6-E16: un solo manifiesto, diez servicios. Secretos y volumenes externos conservados.'
docker stack deploy --resolve-image never -c stack.json cna
python3 esperar-convergencia.py
echo 'Esperando el estado final saludable en VM-2...'
observer
bash ../b5-gateway/instalar-gateway-vm1.sh
tls=(--cacert /etc/ssl/certs/bookstack.crt --tlsv1.3 --tls-max 1.3
     --resolve api.bookstack.local:443:127.0.0.1 --connect-timeout 3 --max-time 10 -sS)
for path in '/v2/search?q=beta' '/v2/audit' '/v2/exports/00000000-0000-0000-0000-000000000000' \
            '/v2/media/00000000-0000-0000-0000-000000000000'; do
  code=$(curl "${tls[@]}" -o /dev/null -w '%{http_code}' "https://api.bookstack.local$path")
  echo "Gateway $path sin clave: HTTP $code"
  [[ $code == 401 ]] || exit 1
done
echo 'Verificando auditoria del evento real de BookStack por el gateway...'
observer --audit
docker stack services cna
date -Is
if [[ $source_mode == git ]]; then
  echo 'PASS F6-E16: despliegue completo desde fuente Git, diez contenedores healthy y cuatro rutas por gateway.'
else
  echo 'PASS tecnico: despliegue completo, diez contenedores healthy y cuatro rutas por gateway.'
  echo 'Pendiente F6-E16 final: repetir desde la exportacion limpia de Git despues del commit de Guillermo.'
fi
echo 'No se borraron volumenes ni se recrearon secretos; BookStack nativo conserva HTTP 200.'
