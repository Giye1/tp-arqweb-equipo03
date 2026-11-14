#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver && -t 0 ]] || {
  echo 'Ejecutar con sudo en una terminal interactiva de VM-1.' >&2; exit 1;
}
cert=/etc/ssl/certs/bookstack.crt
secret=cna_bookstack_export_token
[[ ${1:-3} =~ ^[1-9][0-9]*$ ]] || exit 1
page=${1:-3}
if docker secret inspect "$secret" >/dev/null 2>&1; then
  echo 'El secreto de exportacion ya existe; no se reemplazo.' >&2; exit 1;
fi
body=$(mktemp /run/cna-export-probe.XXXXXX)
cleanup() { unset token_id token_secret; rm -f -- "$body"; }
trap cleanup EXIT
read -r -s -p 'Token ID de la cuenta de exportacion (oculto): ' token_id
printf '\n'
read -r -s -p 'Token Secret (oculto): ' token_secret
printf '\n'
[[ $token_id =~ ^[A-Za-z0-9._-]+$ && $token_secret =~ ^[A-Za-z0-9._-]+$ ]] || {
  echo 'Formato inesperado.' >&2; exit 1;
}
status=$(printf 'header = "Authorization: Token %s:%s"\n' "$token_id" "$token_secret" |
  curl --config - --cacert "$cert" --resolve bookstack.local:443:127.0.0.1 \
    --connect-timeout 5 --max-time 30 --silent --show-error \
    --output "$body" --write-out '%{http_code}' "https://bookstack.local/api/pages/$page/export/markdown")
[[ $status == 200 && -s $body ]] || {
  printf 'Exportacion API HTTP %s. Revisar lectura, API y permiso Export content. No se guardo la credencial.\n' "$status" >&2
  exit 1;
}
status=$(printf 'header = "Authorization: Token %s:%s"\n' "$token_id" "$token_secret" |
  curl --config - --cacert "$cert" --resolve bookstack.local:443:127.0.0.1 \
    --connect-timeout 5 --max-time 15 --silent --show-error \
    --output /dev/null --write-out '%{http_code}' https://bookstack.local/api/users)
[[ $status == 403 ]] || {
  echo 'La comprobacion de restriccion administrativa no devolvio 403; revisar rol. No se guardo el token.' >&2; exit 1;
}
docker config inspect cna_bookstack_ca_v1 >/dev/null
printf '%s:%s' "$token_id" "$token_secret" | docker secret create "$secret" - >/dev/null
unset token_id token_secret
date -Is
printf 'Nodo: %s\n' "$(hostnamectl --static)"
printf 'PASS: exportacion Markdown HTTP 200, administracion de usuarios HTTP 403, TLS verificado.\n'
printf 'Secreto creado: cna_bookstack_export_token. Cuenta de lectura de S1 conservada.\n'
