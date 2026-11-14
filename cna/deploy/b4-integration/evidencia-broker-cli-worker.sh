#!/usr/bin/env bash
set -euo pipefail
set +x
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
audit=$(docker ps --filter label=com.docker.swarm.service.name=cna_audit -q)
broker=$(docker ps --filter label=com.docker.swarm.service.name=cna_nats -q)
for id in "$audit" "$broker"; do
  [[ -n $id && $id != *$'\n'* ]] || { echo 'Se necesita una tarea activa de auditoria y NATS.' >&2; exit 1; }
done
image=natsio/nats-box:0.18.1
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
printf 'Nodo: %s\n' "$(hostnamectl --static)"
date -Is
echo 'F6-E12: CLI oficial de NATS; lectura de mensajes existentes, sin publicar ni consumir con ACK.'
echo 'Credencial transferida por stdin; no se imprime ni se guarda en archivos.'
docker exec "$audit" cat /run/secrets/nats_token |
  docker run --rm -i --network "container:$broker" --user 10001:10001 \
    --read-only --tmpfs /tmp:rw,noexec,nosuid,size=8m \
    --memory 128m --cpus 0.25 --cap-drop ALL --security-opt no-new-privileges \
    --workdir /tmp --env HOME=/tmp --entrypoint /bin/sh "$image" -ec '
      NATS_TOKEN=$(cat)
      export NATS_TOKEN
      nats --version
      echo "Comando: nats stream info BOOKSTACK_PAGES"
      nats --no-context --server nats://127.0.0.1:4222 stream info BOOKSTACK_PAGES
      echo "Comando: nats stream get BOOKSTACK_PAGES --last-for bookstack.page.updated"
      nats --no-context --server nats://127.0.0.1:4222 stream get BOOKSTACK_PAGES --last-for bookstack.page.updated
      echo "Comando: nats stream get CNA_DLQ 1"
      nats --no-context --server nats://127.0.0.1:4222 stream get CNA_DLQ 1
    '
date -Is
echo 'Lectura CLI terminada. Cotejar el event_id de page.updated con F6-E4 y el de DLQ con F6-E13.'
