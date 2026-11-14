#!/usr/bin/env bash
set -euo pipefail
set +x
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
id=$(docker ps --filter label=com.docker.swarm.service.name=cna_audit -q)
[[ -n $id && $id != *$'\n'* ]] || { echo 'Falta una tarea de auditoria activa.' >&2; exit 1; }
printf 'Nodo: %s\n' "$(hostnamectl --static)"
docker exec -i "$id" python -u - <<'PY'
import asyncio
import json
import time
from datetime import datetime, timezone
from uuid import uuid4
import nats
from nats.js.errors import NotFoundError
from audit_svc.config import Settings

async def main():
    settings = Settings()
    nc = await nats.connect(settings.nats_url, token=settings.nats_token,
                            connect_timeout=5, max_reconnect_attempts=2)
    try:
        js = nc.jetstream()
        await js.stream_info('CNA_DLQ')
        event_id = str(uuid4())
        request_id = 'F6-E13-' + uuid4().hex
        # Mensaje deliberadamente incompleto: falta version. No es una subida real.
        event = {'event_id': event_id, 'type': 'media.uploaded',
                 'occurred_at': datetime.now(timezone.utc).isoformat(),
                 'request_id': request_id, 'payload': {}}
        print(datetime.now(timezone.utc).isoformat())
        print('F6-E13: un mensaje de control invalido; no modifica BookStack.')
        print('Causa provocada: sobre incompleto, sin version; rechazo del contrato A3.')
        print('event_id:', event_id)
        print('request_id:', request_id)
        ack = await js.publish('media.uploaded', json.dumps(event).encode())
        print('PubAck original:', ack.stream, 'secuencia:', ack.seq)
        print('Esperando reintentos del consumidor y publicacion en DLQ (hasta 150 s)...')
        subject = 'dlq.audit-svc.media.uploaded'
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            try:
                message = await js.get_last_msg('CNA_DLQ', subject)
            except NotFoundError:
                await asyncio.sleep(1)
                continue
            received = json.loads(message.data)
            if received.get('event_id') == event_id:
                headers = message.headers or {}
                attempts = int(headers.get('X-Delivery-Attempts', '0'))
                assert attempts >= settings.max_attempts, 'DLQ antes de agotar los reintentos'
                assert headers.get('X-Request-ID') == request_id, 'Correlacion perdida'
                print('Stream DLQ: CNA_DLQ; subject:', message.subject)
                print('Secuencia DLQ:', message.seq)
                print('Entregas del original:', attempts)
                print('Limite configurado:', settings.max_attempts)
                print('Motivo:', headers.get('X-Failure'))
                print('Mensaje conservado:', json.dumps(received, ensure_ascii=False))
                print(datetime.now(timezone.utc).isoformat())
                print('PASS F6-E13: mensaje original recibido en DLQ tras agotar reintentos; request_id conservado.')
                return
            await asyncio.sleep(1)
        raise RuntimeError('No se encontro el mensaje de control en DLQ dentro de 150 segundos.')
    finally:
        await nc.close()

asyncio.run(main())
PY
