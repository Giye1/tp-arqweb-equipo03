#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
available=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
free_disk=$(df --output=avail -k . | tail -1 | tr -d ' ')
(( available >= 655360 && free_disk >= 786432 )) || {
  echo 'Falta margen para preparar Jaeger; no se inició nada.'; exit 1;
}
[[ -f /etc/nginx/conf.d/cna-observabilidad-interna.conf ]] || {
  echo 'Falta entrada privada de observabilidad ya preparada.'; exit 1;
}
export C3_PRIVATE_DIR=/var/lib/cna-observabilidad-private
docker compose config --quiet
docker compose pull jaeger
docker compose up -d --no-deps jaeger
echo 'Esperando API de consulta de Jaeger...'
for attempt in $(seq 1 60); do
  if curl -fsS --max-time 3 http://127.0.0.1:16686/api/v3/services >/dev/null 2>&1; then break; fi
  sleep 2
done
if ! curl -fsS --max-time 5 http://127.0.0.1:16686/api/v3/services; then
  docker compose logs --tail 30 jaeger
  exit 1
fi
python3 - <<'PY'
from pathlib import Path
import shutil, subprocess, tempfile
target=Path('/etc/nginx/conf.d/cna-observabilidad-interna.conf')
old=target.read_bytes()
backup=Path(tempfile.mkdtemp(prefix='cna-c3-jaeger.',dir='/var/backups'))
(backup/target.name).write_bytes(old)
try:
    shutil.copyfile('cna-observabilidad-interna.conf',target)
    target.chmod(0o644)
    subprocess.run(['nginx','-t'],check=True)
    subprocess.run(['systemctl','reload','nginx'],check=True)
except Exception:
    target.write_bytes(old)
    subprocess.run(['nginx','-t'],check=True)
    subprocess.run(['systemctl','reload','nginx'],check=True)
    raise
print('\nNginx: ingesta OTLP en la entrada privada 9088; respaldo:',backup)
PY
curl --cacert /etc/ssl/certs/bookstack.crt --resolve bookstack.local:443:127.0.0.1 \
  -fsS --max-time 10 -o /dev/null -w 'BookStack login: HTTP %{http_code}\n' https://bookstack.local/login
docker compose ps jaeger
echo 'PASS base Jaeger: API disponible y ruta privada OTLP preparada.'
echo 'Interfaz: 127.0.0.1:16686 en VM-1; acceder por túnel SSH.'
echo 'Límites de contenedores auxiliares VM-1: 1408 MiB (1024 anteriores + Jaeger 384).'
echo 'Memoria de trazas limitada a 1000; reiniciar Jaeger la vacía. Exportar la evidencia final.'
echo 'Todavía no se instrumentaron los servicios ni se enviaron trazas; F7-E11 pendiente.'
