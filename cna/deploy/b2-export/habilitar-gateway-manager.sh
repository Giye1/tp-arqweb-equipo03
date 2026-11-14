#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
# El init de MinIO en desplegar-servicios-manager.sh solo termina si el
# filtro de VM-2 esta preparado. Requerir su tarea completada antes de publicar.
task=$(docker service ps cna_export_minio_init --no-trunc --format '{{.ID}}' | head -n1)
[[ -n $task && $(docker inspect --type task "$task" --format '{{.Status.State}}') == complete ]] || {
  echo 'Primero completar desplegar-servicios-manager.sh con el filtro preparado.' >&2; exit 1;
}
for spec in 'cna_export 8083 8000' 'cna_minio 9000 9000' 'cna_minio 9001 9001'; do
  read -r service published target <<< "$spec"
  if ! docker service inspect "$service" --format '{{range .Endpoint.Spec.Ports}}{{println .PublishedPort}}{{end}}' | grep -Fxq "$published"; then
    docker service update --detach=false --publish-add "published=$published,target=$target,protocol=tcp,mode=host" "$service"
  fi
done
ready=false
printf 'Esperando dependencias y readyz de exportacion...\n'
for ((attempt=0;attempt<45;attempt++)); do
  if curl -fsS --connect-timeout 2 --max-time 5 http://192.168.145.130:8083/readyz >/dev/null \
      && curl -fsS --connect-timeout 2 --max-time 5 http://192.168.145.130:9000/minio/health/ready >/dev/null; then
    ready=true; break
  fi
  sleep 1
done
[[ $ready == true ]] || { echo 'Exportacion o MinIO no estan listos; revisar logs.' >&2; exit 1; }
bash ../b5-gateway/instalar-gateway-vm1.sh
# La ruta de busqueda ya existia: su 401 no prueba que los nuevos workers
# de Nginx hayan terminado de cargar la ruta /v2/exports tras el reload.
probe=$(mktemp /run/cna-export-route.XXXXXX)
trap 'rm -f -- "$probe"' EXIT
status=000
for ((attempt=0;attempt<20;attempt++)); do
  status=$(curl --cacert /etc/ssl/certs/bookstack.crt --resolve api.bookstack.local:443:127.0.0.1 \
    --tlsv1.3 --tls-max 1.3 --connect-timeout 3 --max-time 5 -sS -o "$probe" \
    -w '%{http_code}' -H 'Content-Type: application/json' -d '{"page_id":3,"format":"pdf"}' \
    https://api.bookstack.local/v2/exports) || status=000
  [[ $status == 401 ]] && break
  sleep 0.3
done
[[ $status == 401 ]] || {
  echo "Se esperaba 401 sin clave de API, se obtuvo $status." >&2
  cat "$probe" >&2; printf '\n' >&2
  exit 1;
}
printf 'PASS: ruta de exportacion preparada con TLS y autenticacion; almacenamiento privado accesible desde VM-1.\n'
printf 'Pendiente ciclo real curl F6-E6 y consola MinIO F6-E7.\n'
