#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
if ! docker secret inspect cna_bookstack_export_token >/dev/null 2>&1; then
  bash guardar-token-export-vm1.sh "${1:-3}"
fi
bash desplegar-servicios-manager.sh
bash habilitar-gateway-manager.sh
printf '\nPreparacion de S3 completada. Ejecutar evidencia-curl-worker.sh en VM-2.\n'
printf 'Todavia faltan los resultados reales F6-E6/F6-E7 para cerrar exportacion.\n'
