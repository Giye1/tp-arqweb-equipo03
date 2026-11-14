import asyncio
import json
import logging
import sys
import time
from datetime import datetime,timezone
from uuid import uuid4
import nats
from audit_svc.broker import ensure_streams
from audit_svc.events import Events
from .store import JOBS, OUTBOX, GROUP, PUBLISHERS
from .source import SourceError


class JsonFormatter(logging.Formatter):
    def __init__(self, service):
        super().__init__()
        self.service=service
    def format(self, record):
        result=dict(timestamp=datetime.now(timezone.utc).isoformat(),level=record.levelname.lower(),
                    service=self.service,request_id=getattr(record,'request_id','-'),message=record.getMessage())
        if hasattr(record,'error_type'):
            result['error_type']=record.error_type
        return json.dumps(result)


def logger(name):
    log=logging.getLogger(name)
    if not log.handlers:
        handler=logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter(name))
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate=False
    return log


async def process(store, source, storage, message_id, job_id, log):
    owner=uuid4().hex
    job=await asyncio.to_thread(store.start,job_id,owner)
    if not job:
        await asyncio.to_thread(store.ack_job,message_id)
        return 'already_terminal'
    request_id=job['request_id']
    log.info('job_running',extra={'request_id':request_id})
    if job['attempts']>5:
        await asyncio.to_thread(store.finish,job,message_id,owner,None,
            {'code':'attempts_exhausted','message':'Se agoto la recuperacion del trabajo.'})
        return 'failed'
    for attempt in range(3):
        try:
            data=await asyncio.to_thread(source.fetch,job)
            result=await asyncio.to_thread(storage.put,job,data)
            # El archivo existe antes de marcar done. Estado, evento de salida
            # y ACK del trabajo se actualizan juntos en Redis.
            committed=await asyncio.to_thread(store.finish,job,message_id,owner,result)
            log.info('job_done' if committed else 'job_lease_lost',extra={'request_id':request_id})
            return 'done' if committed else 'lease_lost'
        except SourceError as exc:
            failure={'code':exc.code,'message':'No fue posible obtener la exportacion de BookStack.'}
            retry=exc.retry
        except asyncio.CancelledError:
            # Sin ACK: otro worker recupera el mensaje pendiente con XAUTOCLAIM.
            raise
        except Exception as exc:
            failure={'code':'storage_unavailable','message':'No fue posible almacenar la exportacion.'}
            retry=True
            log.warning('job_retry',extra={'request_id':request_id,'error_type':type(exc).__name__})
        if not retry or attempt==2:
            await asyncio.to_thread(store.finish,job,message_id,owner,None,failure)
            log.warning('job_failed',extra={'request_id':request_id})
            return 'failed'
        await asyncio.sleep(2**attempt)


class Runtime:
    def __init__(self, settings, store, source, storage, registry=None):
        self.settings,self.store,self.source,self.storage=settings,store,source,storage
        self.log=logger('export-worker' if settings.role=='worker' else 'export-svc')
        self.nc=None
        self.connected=False
        self.worker_ready=False
        self.consumer=uuid4().hex
        self.events=Events(settings.contract_dir)
        self.registry=registry

    async def publisher(self):
        try:
            while True:
                try:
                    await asyncio.to_thread(self.store.initialize)
                    async def on_error(exc):
                        self.log.warning('broker_error',extra={'error_type':type(exc).__name__})
                    self.nc=await nats.connect(self.settings.nats_url,token=self.settings.nats_token,
                        connect_timeout=5,max_reconnect_attempts=2,error_cb=on_error)
                    js=self.nc.jetstream()
                    await ensure_streams(js)
                    self.connected=True
                    while True:
                        row=await asyncio.to_thread(self.store.next,OUTBOX,PUBLISHERS,self.consumer)
                        if not row:
                            continue
                        mid,fields=row
                        event=json.loads(fields['event'])
                        self.events.validate(event)
                        await js.publish(event['type'],json.dumps(event).encode(),
                            headers={'Nats-Msg-Id':event['event_id'],'X-Request-ID':event['request_id']},timeout=5)
                        await asyncio.to_thread(self.store.ack_event,mid)
                        self.log.info('event_published',extra={'request_id':event['request_id']})
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.connected=False
                    self.log.warning('publisher_reconnecting',extra={'error_type':type(exc).__name__})
                    if self.nc:
                        await self.nc.close()
                    await asyncio.sleep(2)
        finally:
            self.connected=False
            if self.nc:
                await self.nc.close()

    async def worker(self):
        from prometheus_client import Counter,Histogram
        count=Counter('export_jobs_total','Trabajos procesados',['state'],registry=self.registry)
        duration=Histogram('export_job_duration_seconds','Duracion de trabajos',registry=self.registry)
        while True:
            try:
                await asyncio.to_thread(self.store.initialize)
                self.worker_ready=True
                row=await asyncio.to_thread(self.store.next,JOBS,GROUP,self.consumer)
                if row:
                    started=time.monotonic()
                    # Limitar el trabajo activo por debajo de la reserva (120 s).
                    # Si agota el plazo queda sin ACK y puede recuperarse.
                    state=await asyncio.wait_for(process(self.store,self.source,self.storage,
                        row[0],row[1]['job_id'],self.log),timeout=90)
                    count.labels(state).inc()
                    duration.observe(time.monotonic()-started)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.worker_ready=False
                self.log.warning('worker_reconnecting',extra={'error_type':type(exc).__name__})
                await asyncio.sleep(2)

    async def ping(self):
        await asyncio.to_thread(self.store.ping)
        await asyncio.to_thread(self.storage.ping)
        if not self.connected or self.nc is None or not self.nc.is_connected:
            raise RuntimeError('Publicador no disponible')
        await self.nc.flush(timeout=3)
        await self.nc.jetstream().account_info()
        if self.settings.role=='worker':
            if not self.worker_ready:
                raise RuntimeError('Worker no inicializado')
            await asyncio.to_thread(self.source.ping)
