#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || exit 1
id=$(docker ps --filter label=com.docker.swarm.service.name=cna_media -q)
[[ -n $id && $id != *$'\n'* ]] || { echo 'Falta servicio S4 activo.' >&2; exit 1; }
work=$(mktemp -d /run/cna-media-e8.XXXXXX)
cleanup() { case "$work" in /run/cna-media-e8.*) rm -rf -- "$work" ;; esac; }
trap cleanup EXIT
docker exec "$id" cat /run/configs/bookstack-ca.crt > "$work/ca.crt"
key=$(docker exec "$id" cat /run/secrets/media_api_key)
printf 'header = "X-API-Key: %s"\n' "$key" > "$work/api.conf"
unset key
docker exec "$id" python -c 'from PIL import Image; import sys; Image.new("RGB",(640,480),"teal").save(sys.stdout.buffer,format="PNG")' > "$work/control.png"
opts=(--cacert "$work/ca.crt" --resolve api.bookstack.local:443:192.168.145.129
  --tlsv1.3 --tls-max 1.3 --connect-timeout 5 --max-time 30 -sS --config "$work/api.conf")
printf 'Nodo: %s\n' "$(hostnamectl --static)"
date -Is
printf 'F6-E8 / B2.4: imagen de control PNG 640x480 generada para esta prueba.\n'
idem="F6-E8-$(openssl rand -hex 12)"
status=$(curl "${opts[@]}" -H "Idempotency-Key: $idem" -F "file=@$work/control.png;type=image/png" \
  -F page_id=3 -D "$work/post.headers" -o "$work/media.json" -w '%{http_code}' https://api.bookstack.local/v2/media)
printf 'POST /v2/media: HTTP %s\n' "$status"
cat "$work/media.json"; printf '\n'
[[ $status == 200 ]] || exit 1
media=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["media_id"])' "$work/media.json")
status=$(curl "${opts[@]}" -o "$work/meta.json" -w '%{http_code}' "https://api.bookstack.local/v2/media/$media")
[[ $status == 200 ]] || exit 1
printf 'GET metadatos: HTTP 200.\n'
status=$(curl "${opts[@]}" -o "$work/original.png" -w '%{http_code}' "https://api.bookstack.local/v2/media/$media/content")
[[ $status == 200 ]] || exit 1
cmp -s "$work/control.png" "$work/original.png"
printf 'GET original: HTTP 200; bytes identicos al archivo subido.\n'
status=$(curl "${opts[@]}" -o "$work/thumbnail.png" -w '%{http_code}' "https://api.bookstack.local/v2/media/$media/thumbnail")
[[ $status == 200 ]] || exit 1
printf 'GET miniatura via gateway: HTTP 200.\n'
docker exec -i "$id" python -c 'from PIL import Image; import sys; im=Image.open(sys.stdin.buffer); assert im.format=="PNG" and im.size==(320,240); print("Miniatura PNG:",im.size,"; proporcion conservada.")' < "$work/thumbnail.png"
# La misma clave debe devolver el mismo recurso y no producir otro evento.
status=$(curl "${opts[@]}" -H "Idempotency-Key: $idem" -F "file=@$work/control.png;type=image/png" \
  -F page_id=3 -o "$work/retry.json" -w '%{http_code}' https://api.bookstack.local/v2/media)
[[ $status == 200 ]] || exit 1
python3 - "$work/media.json" "$work/retry.json" <<'PY'
import json,sys
assert json.load(open(sys.argv[1]))==json.load(open(sys.argv[2]))
print('Idempotencia: segunda solicitud conserva media_id y metadatos.')
PY
docker exec -i "$id" python -u - "$media" <<'PY'
import asyncio,json,sys
import nats
from nats.js.errors import NotFoundError
from media_svc.config import Settings
from media_svc.store import Store
from audit_svc.events import Events
async def main():
    settings=Settings(); store=Store(settings); media_id=sys.argv[1]
    nc=await nats.connect(settings.nats_url,token=settings.nats_token,connect_timeout=5,max_reconnect_attempts=1)
    try:
        js=nc.jetstream(timeout=3)
        for _ in range(30):
            record=store.get(media_id)
            try: message=await js.get_last_msg('PLATFORM_EVENTS',subject='media.uploaded')
            except NotFoundError:
                await asyncio.sleep(0.5); continue
            event=json.loads(message.data)
            if record and record['published'] and event['payload']['media_id']==media_id:
                assert event['event_id']==record['event']['event_id']
                assert event['request_id']==record['event']['request_id']
                Events(settings.contract_dir).validate(event)
                print('Evento real en JetStream:',json.dumps(event,ensure_ascii=False))
                print('Outbox confirmado despues de PubAck; request_id conservado.')
                return
            await asyncio.sleep(0.5)
        raise RuntimeError('No se confirmo media.uploaded; F6-E8 pendiente.')
    finally: await nc.close()
asyncio.run(main())
PY
grep -i '^x-request-id:' "$work/post.headers" | tr -d '\r'
date -Is
printf 'PASS F6-E8: subida, descarga de original y miniatura por gateway, y media.uploaded real confirmado.\n'
printf 'B2 requiere ademas la revision final de requisitos comunes por servicio.\n'
