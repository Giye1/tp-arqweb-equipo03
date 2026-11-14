#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || exit 1
printf 'Nodo: %s\n' "$(hostnamectl --static)"
date -Is
printf 'B2: recrear S3/S4 para comprobar conservacion de datos externos.\n'
printf 'S2 ya tiene ensayo de recreacion y persistencia registrado; S1 fue reemplazado durante F6-E4.\n'
for service in cna_export cna_export_worker cna_media; do
  printf '\nServicio: %s\n' "$service"
  docker service ps "$service" --filter desired-state=running --format 'ANTES: {{.ID}} {{.CurrentState}}'
  docker service update --force --detach=false "$service"
  docker service ps "$service" --filter desired-state=running --format 'DESPUES: {{.ID}} {{.CurrentState}}'
done
printf '\nRecreacion completada. Ejecutar verificar-worker.py en VM-2 para validar datos y requisitos comunes.\n'
