#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
[[ -f nats.conf ]] || { echo 'Falta nats.conf junto al script.' >&2; exit 1; }
name="cna_nats_health_$(sha256sum nats.conf | cut -c1-12)"
if ! docker config inspect "$name" >/dev/null 2>&1; then
  docker config create "$name" nats.conf >/dev/null
fi
options=()
present=false
while IFS='|' read -r config target; do
  if [[ "$target" == /etc/nats/nats.conf ]]; then
    if [[ "$config" == "$name" ]]; then
      present=true
    else
      options+=(--config-rm "$config")
    fi
  fi
done < <(docker service inspect cna_nats --format '{{range .Spec.TaskTemplate.ContainerSpec.Configs}}{{.ConfigName}}|{{.File.Name}}{{println}}{{end}}')
if [[ "$present" == false ]]; then
  options+=(--config-add "source=$name,target=/etc/nats/nats.conf,mode=0444")
fi
docker service update --detach=false "${options[@]}" \
  --health-cmd '/bin/busybox wget -q -O /dev/null http://127.0.0.1:8222/healthz' \
  --health-interval 10s --health-timeout 3s --health-retries 3 \
  --health-start-period 20s cna_nats
echo 'Healthcheck NATS configurado. Monitoreo interno en 127.0.0.1:8222; sin puerto publicado.'
echo 'Se conservaron el volumen, los secretos y el script de arranque.'
docker stack services cna
