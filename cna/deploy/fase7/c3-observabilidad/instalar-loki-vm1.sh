#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo en VM-1 arqwebserver.'; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
[[ -f /var/lib/cna-observabilidad-private/grafana-admin-password ]] || {
  echo 'Falta la preparación previa de Grafana.'; exit 1;
}
available=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
free_disk=$(df --output=avail -k . | tail -1 | tr -d ' ')
(( available >= 786432 && free_disk >= 1048576 )) || {
  echo 'Falta margen para Loki; no se inició nada.'; exit 1;
}
export C3_PRIVATE_DIR=/var/lib/cna-observabilidad-private
docker compose config --quiet
docker compose pull loki
docker volume create cna_observabilidad_loki_data >/dev/null
# Preparar exclusivamente el volumen auxiliar, usando una imagen ya existente.
docker run --rm --network none --read-only --user 0:0 --cap-drop ALL \
  --cap-add CHOWN --cap-add FOWNER --entrypoint /bin/sh \
  --mount type=volume,src=cna_observabilidad_loki_data,dst=/loki \
  grafana/grafana:13.3.1 -c 'chown 10001:10001 /loki; chmod 700 /loki'
docker compose run --rm --no-deps loki -config.file=/etc/loki/config.yaml -verify-config=true
docker compose up -d --no-deps loki
echo 'Esperando readiness de Loki...'
for attempt in $(seq 1 60); do
  if curl -fsS --max-time 3 http://127.0.0.1:3100/ready >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS --max-time 5 http://127.0.0.1:3100/ready
docker compose restart grafana
echo 'Esperando Grafana con la fuente Loki...'
for attempt in $(seq 1 60); do
  if curl -fsS --max-time 3 http://127.0.0.1:3000/api/health >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS --max-time 5 http://127.0.0.1:3000/api/health
docker compose ps
echo 'PASS base de logs: Loki listo en loopback y fuente configurada en Grafana.'
echo 'Límites VM-1: Grafana 512 + Prometheus 256 + Loki 256 = 1024 MiB.'
echo 'Todavía no se enviaron logs ni se modificó el webhook. F7-E10 aún pendiente.'
