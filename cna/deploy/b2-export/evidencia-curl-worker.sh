#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
page=${1:-3}
format=${2:-pdf}
[[ $page =~ ^[1-9][0-9]*$ && ( $format == pdf || $format == markdown ) ]] || exit 1
id=$(docker ps --filter label=com.docker.swarm.service.name=cna_export_worker -q)
[[ -n $id && $id != *$'\n'* ]] || { echo 'Falta un worker de exportacion activo.' >&2; exit 1; }
work=$(mktemp -d /run/cna-export-e6.XXXXXX)
cleanup() { case "$work" in /run/cna-export-e6.*) rm -rf -- "$work" ;; esac; }
trap cleanup EXIT
docker exec "$id" cat /run/configs/bookstack-ca.crt > "$work/ca.crt"
key=$(docker exec "$id" cat /run/secrets/export_api_key)
printf 'header = "X-API-Key: %s"\n' "$key" > "$work/api.conf"
unset key
curl_opts=(--cacert "$work/ca.crt" --resolve api.bookstack.local:443:192.168.145.129
  --tlsv1.3 --tls-max 1.3 --connect-timeout 5 --max-time 20 -sS)
printf 'Nodo: %s\n' "$(hostnamectl --static)"
date -Is
printf 'F6-E6: ciclo real de exportacion por gateway con curl.\n'
printf 'curl POST /v2/exports: page_id=%s format=%s\n' "$page" "$format"
status=$(curl "${curl_opts[@]}" --config "$work/api.conf" \
  -H 'Content-Type: application/json' -H "Idempotency-Key: F6-E6-$(openssl rand -hex 12)" \
  -d "{\"page_id\":$page,\"format\":\"$format\"}" \
  -D "$work/post.headers" -o "$work/post.json" -w '%{http_code}' https://api.bookstack.local/v2/exports)
printf 'HTTP %s\n' "$status"
cat "$work/post.json"; printf '\n'
[[ $status == 202 ]] || exit 1
job=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["job_id"])' "$work/post.json")
state=''
for ((attempt=0;attempt<180;attempt++)); do
  status=$(curl "${curl_opts[@]}" --config "$work/api.conf" \
    -o "$work/job.json" -w '%{http_code}' "https://api.bookstack.local/v2/exports/$job")
  [[ $status == 200 ]] || { cat "$work/job.json"; exit 1; }
  next=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["state"])' "$work/job.json")
  if [[ $next != "$state" ]]; then printf 'GET job: HTTP 200; state=%s\n' "$next"; state=$next; fi
  case $state in
    done) break ;;
    failed) cat "$work/job.json"; exit 1 ;;
  esac
  sleep 0.5
done
[[ $state == done ]] || { echo 'El job no termino dentro de la ventana de prueba.' >&2; exit 1; }
python3 - "$work" <<'PY'
import json,sys
from pathlib import Path
from urllib.parse import urlsplit
root=Path(sys.argv[1]); job=json.loads((root/'job.json').read_text())
url=job['file']['url']; p=urlsplit(url)
assert p.scheme=='https' and p.netloc=='api.bookstack.local' and p.path.startswith('/exports/')
assert not any(c in url for c in '\r\n"')
(root/'object.conf').write_text('url = "'+url+'"\n')
job['file']['url']=p.scheme+'://'+p.netloc+p.path+'?firma_oculta'
print(json.dumps(job,ensure_ascii=False,indent=2))
PY
status=$(curl "${curl_opts[@]}" --config "$work/object.conf" \
  -o "$work/download" -w '%{http_code}')
[[ $status == 200 ]] || { printf 'Descarga HTTP %s; revisar gateway o firma.\n' "$status"; exit 1; }
python3 - "$work" "$format" <<'PY'
from pathlib import Path
import json,hashlib,sys
root=Path(sys.argv[1]); job=json.loads((root/'job.json').read_text())
data=(root/'download').read_bytes()
assert len(data)==job['file']['size_bytes'] and len(data)>0
if sys.argv[2]=='pdf': assert data.startswith(b'%PDF-')
else: data.decode('utf-8')
print('Archivo por URL prefirmada: HTTP 200; bytes:',len(data))
print('SHA-256:',hashlib.sha256(data).hexdigest())
print('expires_at:',job['file']['expires_at'])
PY
printf 'Esperando vencimiento de la URL (hasta 65 s)...\n'
delay=$(python3 - "$work/job.json" <<'PY'
from datetime import datetime,timezone
import json,sys,math
at=datetime.fromisoformat(json.load(open(sys.argv[1]))['file']['expires_at'].replace('Z','+00:00'))
print(max(0,min(65,math.ceil((at-datetime.now(timezone.utc)).total_seconds())+2)))
PY
)
sleep "$delay"
status=$(curl "${curl_opts[@]}" --config "$work/object.conf" -o "$work/expired.xml" -w '%{http_code}')
[[ $status == 403 ]] || { printf 'Vencimiento no confirmado: HTTP %s.\n' "$status"; exit 1; }
printf 'Misma URL despues de vencer: HTTP 403.\n'
grep -i '^x-request-id:' "$work/post.headers" | tr -d '\r'
date -Is
printf 'PASS F6-E6: POST 202, job done, archivo real descargado con curl y URL vencida rechazada.\n'
printf 'Objeto conservado en bucket exports: %s.%s\n' "$job" "$( [[ $format == pdf ]] && echo pdf || echo md )"
printf 'F6-E7 requiere ademas la captura del objeto en la consola MinIO.\n'
