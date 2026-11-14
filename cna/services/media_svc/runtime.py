import asyncio
import json
import logging
import ssl
import sys
from datetime import datetime,timezone
from urllib.request import Request,build_opener,HTTPSHandler,ProxyHandler
from urllib.error import HTTPError
import nats
from audit_svc.broker import ensure_streams
from audit_svc.events import Events


class JsonFormatter(logging.Formatter):
    def format(self,record):
        result=dict(timestamp=datetime.now(timezone.utc).isoformat(),level=record.levelname.lower(),
            service='media-svc',request_id=getattr(record,'request_id','-'),message=record.getMessage())
        if hasattr(record,'error_type'): result['error_type']=record.error_type
        return json.dumps(result)


LOG=logging.getLogger('media-svc')
if not LOG.handlers:
    handler=logging.StreamHandler(sys.stdout); handler.setFormatter(JsonFormatter()); LOG.addHandler(handler)
LOG.setLevel(logging.INFO); LOG.propagate=False


class Reader:
    def __init__(self,settings):
        self.settings=settings
        self.opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile=str(settings.bookstack_ca))))

    def visible(self,page_id,request_id):
        req=Request(self.settings.bookstack_url+'/api/pages/'+str(page_id),headers={
            'Authorization':'Token '+self.settings.bookstack_token,'X-Request-ID':request_id})
        try:
            with self.opener.open(req,timeout=5): return True
        except HTTPError as exc:
            if exc.code in (403,404): return False
            raise RuntimeError('BookStack no disponible') from None


def publish_pending(store,validator):
    # Materializar solo las pequeñas filas de metadatos de la tanda, no imagenes.
    return list(store.pending())


class Runtime:
    def __init__(self,settings,store):
        self.settings,self.store=settings,store
        self.events=Events(settings.contract_dir)
        self.nc=None; self.connected=False

    async def run(self):
        try:
            while True:
                try:
                    async def on_error(exc):
                        LOG.warning('broker_error',extra={'error_type':type(exc).__name__})
                    self.nc=await nats.connect(self.settings.nats_url,token=self.settings.nats_token,
                        connect_timeout=5,max_reconnect_attempts=2,error_cb=on_error)
                    js=self.nc.jetstream()
                    await ensure_streams(js)
                    self.connected=True
                    while True:
                        rows=await asyncio.to_thread(publish_pending,self.store,self.events)
                        for record,etag in rows:
                            event=record['event']; self.events.validate(event)
                            await js.publish('media.uploaded',json.dumps(event).encode(),
                                headers={'Nats-Msg-Id':event['event_id'],'X-Request-ID':event['request_id']},timeout=5)
                            await asyncio.to_thread(self.store.sent,record,etag)
                            LOG.info('media_uploaded',extra={'request_id':event['request_id']})
                        await asyncio.sleep(0.5)
                except asyncio.CancelledError: raise
                except Exception as exc:
                    self.connected=False
                    LOG.warning('publisher_reconnecting',extra={'error_type':type(exc).__name__})
                    if self.nc: await self.nc.close()
                    await asyncio.sleep(2)
        finally:
            self.connected=False
            if self.nc: await self.nc.close()

    async def ping(self):
        await asyncio.to_thread(self.store.ping)
        if not self.connected or self.nc is None or not self.nc.is_connected:
            raise RuntimeError('Publicador no disponible')
        await self.nc.flush(timeout=3)
        await self.nc.jetstream().account_info()

