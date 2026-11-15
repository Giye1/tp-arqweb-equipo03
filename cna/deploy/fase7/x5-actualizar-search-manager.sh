#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo bash solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")/../../.."
sha256sum --check SHA256SUMS
source cna/deploy/fase7/x5-build.env
[[ $(docker node inspect cna-node1 --format '{{.Status.State}}') == ready ]]
[[ $(docker service inspect cna_search --format '{{.Spec.Mode.Replicated.Replicas}}') == 1 ]]
previous=$(docker service inspect cna_search --format '{{.Spec.TaskTemplate.ContainerSpec.Image}}')
updated=false
cleanup() {
  local result=$?
  if [[ $result != 0 && $updated == true ]]; then
    echo 'La comprobacion no termino correctamente. Restaurando imagen anterior de S1.' >&2
    docker service update --image "$previous" --no-resolve-image --detach=false cna_search || true
  fi
}
trap cleanup EXIT
updated=true
docker service update --image "$SEARCH_IMAGE" --no-resolve-image --detach=false cna_search
for ((i=0;i<80;i++)); do
  if curl --fail --silent --show-error --connect-timeout 3 --max-time 6 \
      http://192.168.145.130:8081/readyz >/dev/null; then
    curl --fail --silent --show-error --connect-timeout 3 --max-time 6 \
      http://192.168.145.130:8081/metrics | grep -E '^bookstack_(calls_in_flight|calls_limit|circuit_state) '
    curl --fail --silent --show-error --cacert /etc/ssl/certs/bookstack.crt \
      --resolve bookstack.local:443:127.0.0.1 --connect-timeout 3 --max-time 6 \
      -o /dev/null -w 'BookStack login: HTTP %{http_code}\n' https://bookstack.local/login
    date -Iseconds
    printf 'S1 actualizado: %s\n' "$SEARCH_IMAGE"
    echo 'PASS preparacion X5: S1 ready y protecciones disponibles. No se aplico latencia.'
    exit 0
  fi
  sleep 3
done
echo 'S1 no quedo listo dentro del plazo; no ejecutar tc netem.' >&2
exit 1
