#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo solo en VM-1 arqwebserver.' >&2; exit 1;
}
original=$(docker service inspect cna_search --format '{{.Spec.Mode.Replicated.Replicas}}')
[[ $original == 1 ]] || { echo 'Se esperaba una replica de busqueda; no se modifico el servicio.' >&2; exit 1; }
work=$(mktemp -d /run/cna-b5-503.XXXXXX)
changed=false
restore() {
  if [[ $changed == true ]]; then
    echo 'Restaurando la replica original de busqueda...'
    if docker service update --replicas "$original" --detach=false cna_search; then
      changed=false
    else
      echo 'ERROR de restauracion. Ejecutar: sudo docker service scale cna_search=1' >&2
      return 1
    fi
  fi
}
cleanup() {
  result=$?
  trap - EXIT
  restore || result=1
  rm -f -- "$work/body.json" "$work/headers.txt"
  rmdir -- "$work"
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
tls=(--cacert /etc/ssl/certs/bookstack.crt --tlsv1.3 --tls-max 1.3
  --connect-timeout 3 --max-time 20 -sS)
native() {
  curl "${tls[@]}" --resolve bookstack.local:443:127.0.0.1 \
    -o /dev/null -w '%{http_code}' https://bookstack.local/login
}
echo "Nodo: $(hostnamectl --static)"
date -Is
before=$(native)
echo "BookStack antes: HTTP $before"
[[ $before == 200 ]] || exit 1
echo 'B5: pausa temporal de S1 para comprobar 503 JSON; volumenes y datos intactos.'
changed=true
docker service update --replicas 0 --detach=false cna_search
status=$(curl "${tls[@]}" --resolve api.bookstack.local:443:127.0.0.1 \
  -D "$work/headers.txt" -o "$work/body.json" -w '%{http_code}' \
  'https://api.bookstack.local/v2/search?q=beta')
echo "Gateway con S1 detenido: HTTP $status"
[[ $status == 503 ]] || { cat "$work/body.json"; exit 1; }
python3 - "$work/body.json" "$work/headers.txt" <<'PY'
import json,sys
payload=json.load(open(sys.argv[1]))
headers={}
for line in open(sys.argv[2]):
    if ':' in line:
        k,v=line.split(':',1)
        headers[k.lower()]=v.strip()
assert 'application/json' in headers.get('content-type','')
assert payload['error']['code']=='service_unavailable'
assert payload['error']['request_id']==headers.get('x-request-id')
print('Content-Type:',headers['content-type'])
print('X-Request-ID:',headers['x-request-id'])
print(json.dumps(payload,ensure_ascii=False,indent=2))
PY
during=$(native)
echo "BookStack con S1 detenido: HTTP $during"
[[ $during == 200 ]] || exit 1
restore
ready=false
for ((i=1;i<=45;i++)); do
  if status=$(curl -sS --connect-timeout 2 --max-time 3 -o /dev/null -w '%{http_code}' \
      http://192.168.145.130:8081/readyz 2>/dev/null) && [[ $status == 200 ]]; then
    ready=true
    break
  fi
  sleep 1
done
[[ $ready == true ]] || { echo 'S1 recreado, pero readiness aun no es 200; revisar antes de continuar.' >&2; exit 1; }
echo 'Busqueda restaurada: /readyz HTTP 200.'
after=$(native)
echo "BookStack despues: HTTP $after"
[[ $after == 200 ]] || exit 1
date -Is
echo 'PASS B5: 503 JSON uniforme con S1 detenido, BookStack HTTP 200 y busqueda restaurada.'
echo 'No sustituye los experimentos ni las mediciones de Fase 7.'
