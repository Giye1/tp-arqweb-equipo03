#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
container=$(docker ps --filter label=com.docker.swarm.service.name=cna_search -q)
[[ -n $container && $container != *$'\n'* ]] || {
  echo 'Se necesita un unico contenedor de busqueda activo.' >&2; exit 1;
}
printf 'Nodo: %s\n' "$(hostnamectl --static)"
docker exec -i "$container" python -u - "${1:-https://bookstack.local/books/pruebas-cna/page/prueba-temporal-de-borrado-cna}" <<'PY'
import asyncio
import http.client
import json
import socket
import ssl
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
import nats
from nats.js.errors import NotFoundError
from search_svc.config import Settings
from search_svc.bookstack import Reader
from search_svc.store import Store

TERM = 'verificacionborradocna'

def search(settings, context):
    class Connection(http.client.HTTPSConnection):
        def connect(self):
            raw=socket.create_connection(('192.168.145.129',443),timeout=self.timeout)
            self.sock=context.wrap_socket(raw,server_hostname='api.bookstack.local')
    conn=Connection('api.bookstack.local',timeout=6,context=context)
    try:
        conn.request('GET','/v2/search?'+urlencode({'q':TERM,'entity_type':'page'}),
                     headers={'X-API-Key':settings.api_key})
        response=conn.getresponse()
        data=json.loads(response.read())
        if response.status != 200:
            raise RuntimeError('Gateway HTTP '+str(response.status))
        return data,response.getheader('X-Request-ID')
    finally:
        conn.close()

async def main(url):
    settings=Settings()
    reader=Reader(settings)
    store=Store(settings,reader)
    context=ssl.create_default_context(cafile=str(settings.bookstack_ca))
    context.minimum_version=context.maximum_version=ssl.TLSVersion.TLSv1_3
    print(datetime.now(timezone.utc).isoformat(),flush=True)
    print('B2.1: borrado real de pagina temporal. Solo lectura; no modifica paginas ni publica eventos.',flush=True)
    # Se espera tambien una reconciliacion periodica si la pagina acaba de crearse.
    deadline=time.monotonic()+90
    page_id=None
    print('Buscando la pagina temporal por gateway...',flush=True)
    while time.monotonic()<deadline:
        before,_=await asyncio.to_thread(search,settings,context)
        target=next((row for row in before['items'] if row['url'].rstrip('/')==url.rstrip('/')),None)
        if target:
            page_id=int(target['entity_id'])
            break
        await asyncio.sleep(1)
    if page_id is None:
        raise RuntimeError('La pagina no aparece en busqueda. No borrarla; revisar contenido, permisos y eventos.')
    with store.connect() as conn:
        indexed=conn.execute("SELECT entity_id FROM search_documents WHERE entity_type='page' AND entity_id=%s",(page_id,)).fetchone()
    if not indexed:
        raise RuntimeError('Falta la fila inicial en el indice; no continuar.')
    if not await asyncio.to_thread(reader.detail,'page',page_id,'B2-S1-delete-before'):
        raise RuntimeError('La API no permite leer la pagina inicial; no continuar.')
    nc=await nats.connect(settings.nats_url,token=settings.nats_token,connect_timeout=5,max_reconnect_attempts=2)
    try:
        js=nc.jetstream(timeout=3)
        baseline_seq=(await js.stream_info('BOOKSTACK_PAGES')).state.last_seq
        print('ANTES: pagina',page_id,'en el indice y en la busqueda HTTPS por gateway.',flush=True)
        print(json.dumps(before,ensure_ascii=False,indent=2),flush=True)
        print('AHORA: en BookStack, eliminar SOLO la pagina temporal y confirmar. No vaciar la papelera.',flush=True)
        print('Esperando hasta 180 segundos el evento real y su procesamiento...',flush=True)
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            try:
                message=await js.get_last_msg('BOOKSTACK_PAGES',subject='bookstack.page.deleted')
            except NotFoundError:
                await asyncio.sleep(0.5)
                continue
            event=json.loads(message.data)
            if (message.seq<=baseline_seq or event.get('type')!='bookstack.page.deleted'
                    or str(event.get('payload',{}).get('page_id'))!=str(page_id)):
                await asyncio.sleep(0.5)
                continue
            with store.connect() as conn:
                applied=conn.execute('SELECT applied_at FROM search_events WHERE event_id=%s',(event['event_id'],)).fetchone()
                remaining=conn.execute("SELECT count(*) AS total FROM search_documents WHERE entity_type='page' AND entity_id=%s",(page_id,)).fetchone()['total']
            if applied and remaining==0:
                after,request_id=await asyncio.to_thread(search,settings,context)
                if not any(int(row['entity_id'])==page_id for row in after['items']):
                    break
            await asyncio.sleep(0.5)
        else:
            raise RuntimeError('No se confirmaron evento nuevo, consumo y eliminacion en 180 s; B2.1 borrado pendiente.')
        print('Evento real:',json.dumps(event,ensure_ascii=False),flush=True)
        print('Evento confirmado en search_events:',event['event_id'],flush=True)
        print('DESPUES: filas de esta pagina en search_documents:',remaining,flush=True)
        print('Consulta gateway:',json.dumps(after,ensure_ascii=False),flush=True)
        print('X-Request-ID:',request_id,flush=True)
        print(datetime.now(timezone.utc).isoformat(),flush=True)
        print('PASS B2.1: evento page.deleted nuevo procesado por S1; pagina eliminada del indice y ausente en gateway.',flush=True)
        print('No se mide CA-3 en este ensayo. La pagina de prueba alfa/beta no se modifico.',flush=True)
    finally:
        await nc.close()

asyncio.run(main(sys.argv[1]))
PY
