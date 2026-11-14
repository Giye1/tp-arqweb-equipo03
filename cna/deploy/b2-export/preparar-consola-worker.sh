#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || exit 1
id=$(docker ps --filter label=com.docker.swarm.service.name=cna_minio -q)
[[ -n $id && $id != *$'\n'* ]] || exit 1
private=/home/arqweb/.cna-private
install -d -m 700 -o arqweb -g arqweb "$private"
docker exec "$id" cat /run/secrets/minio_root_password > "$private/minio-console-password"
chown arqweb:arqweb "$private/minio-console-password"
chmod 600 "$private/minio-console-password"
printf 'Acceso administrativo F6-E7 preparado en archivo privado; no se imprime la contrasena.\n'
printf 'Usuario de consola: cnaadmin. Acceder mediante tunel SSH por VM-1.\n'
