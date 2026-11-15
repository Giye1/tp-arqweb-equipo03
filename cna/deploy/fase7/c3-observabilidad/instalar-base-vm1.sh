#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || { echo 'Ejecutar con sudo en VM-1 arqwebserver.'; exit 1; }
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
available=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
free_disk=$(df --output=avail -k . | tail -1 | tr -d ' ')
(( available >= 1572864 && free_disk >= 2621440 )) || { echo 'Falta RAM o disco para preparar observabilidad; no se inicio nada.'; exit 1; }
private=/var/lib/cna-observabilidad-private
install -d -m 700 "$private"
if [[ ! -f "$private/grafana-admin-password" ]]; then
  read -rsp 'Elegí una contraseña para Grafana (mínimo 12 caracteres; entrada oculta): ' password; echo
  [[ ${#password} -ge 12 ]] || { echo 'Debe tener al menos 12 caracteres.'; exit 1; }
  read -rsp 'Repetí la contraseña: ' confirmation; echo
  [[ "$password" == "$confirmation" ]] || { echo 'No coinciden; ejecutar de nuevo.'; exit 1; }
  (umask 077; printf '%s' "$password" > "$private/grafana-admin-password")
  unset password confirmation
  chown 472:472 "$private/grafana-admin-password"
  chmod 400 "$private/grafana-admin-password"
fi
export C3_PRIVATE_DIR="$private"
docker compose config --quiet
docker compose pull prometheus grafana
docker compose run --rm --no-deps --entrypoint /bin/promtool prometheus check config /etc/prometheus/prometheus.yml
docker compose up -d prometheus grafana
for attempt in $(seq 1 60); do
  if curl -fsS --max-time 2 http://127.0.0.1:9090/-/ready >/dev/null 2>&1 && curl -fsS --max-time 2 http://127.0.0.1:3000/api/health >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS --max-time 3 http://127.0.0.1:9090/-/ready
curl -fsS --max-time 3 http://127.0.0.1:3000/api/health
printf '\nNodo: '; hostnamectl --static
docker compose ps
printf '\nBase C3 iniciada: Grafana y Prometheus, limites conjuntos 768 MiB.\nUsuario Grafana: sofi; contraseña elegida en esta terminal.\nAcceso solo local por tunel SSH. No se cambiaron Nginx, firewall, replicas ni servicios CNA.\nPendiente: revisar targets, completar colas/worker, logs, trazas y alerta. C3 NO esta completo.\n'
