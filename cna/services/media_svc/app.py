import asyncio
import hmac
import re
import time
from contextlib import asynccontextmanager,suppress
from uuid import UUID,uuid4
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse,Response
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from prometheus_client import CollectorRegistry,Counter,Histogram,generate_latest,CONTENT_TYPE_LATEST
from .config import Settings
from .images import process,InvalidMedia,MAX_BYTES
from .store import Store,public
from .runtime import Runtime,Reader,LOG


def create_app(settings=None,store=None,runtime=None,reader=None):
    settings=settings or Settings(); store=store or Store(settings)
    runtime=runtime or Runtime(settings,store); reader=reader or Reader(settings)
    registry=CollectorRegistry()
    count=Counter('http_requests_total','Peticiones HTTP por codigo',['code'],registry=registry)
    latency=Histogram('http_request_duration_seconds','Latencia HTTP',registry=registry)
    gate=asyncio.Semaphore(1)

    @asynccontextmanager
    async def lifespan(app):
        task=asyncio.create_task(runtime.run())
        try: yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError): await task

    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    def error(request,status,code,message='Solicitud no valida.'):
        return JSONResponse(status_code=status,content={'error':dict(code=code,message=message,request_id=request.state.request_id)})

    @app.middleware('http')
    async def instrument(request,call_next):
        started=time.perf_counter(); rid=request.headers.get('X-Request-ID','')
        request.state.request_id=rid if re.fullmatch('[A-Za-z0-9._-]{1,128}',rid) else uuid4().hex
        try:
            if request.url.path.startswith('/v2/') and not hmac.compare_digest(
                request.headers.get('X-API-Key','').encode(),settings.api_key.encode()):
                response=error(request,401,'unauthorized','Credencial ausente o invalida.')
            elif request.method=='POST' and int(request.headers.get('Content-Length','0'))>MAX_BYTES+65536:
                response=error(request,413,'payload_too_large')
            else: response=await call_next(request)
        except InvalidMedia as exc: response=error(request,exc.status,exc.code)
        except Exception as exc:
            LOG.error('request_failed',extra={'request_id':request.state.request_id,'error_type':type(exc).__name__})
            response=error(request,503,'service_unavailable','El servicio o una dependencia no esta disponible.')
        count.labels(str(response.status_code)).inc(); latency.observe(time.perf_counter()-started)
        response.headers['X-Request-ID']=request.state.request_id
        LOG.info('http_request',extra={'request_id':request.state.request_id})
        return response

    @app.exception_handler(InvalidMedia)
    async def media_error(request,exc): return error(request,exc.status,exc.code)

    @app.exception_handler(HTTPException)
    async def http_error(request,exc): return error(request,exc.status_code,'not_found' if exc.status_code==404 else 'invalid_request')

    @app.get('/healthz')
    def health(): return {'status':'ok','service':'media-svc'}

    @app.get('/readyz')
    async def ready(request:Request):
        try: await runtime.ping()
        except Exception: return error(request,503,'service_unavailable')
        return {'status':'ready','service':'media-svc'}

    @app.get('/metrics')
    def metrics(): return Response(generate_latest(registry),media_type=CONTENT_TYPE_LATEST)

    @app.post('/v2/media')
    async def upload(request:Request):
        key=request.headers.get('Idempotency-Key','')
        if not re.fullmatch('[A-Za-z0-9._-]{8,128}',key): raise InvalidMedia(400,'invalid_request')
        async with gate:
            async with request.form(max_files=1,max_fields=1,max_part_size=65536) as form:
                if set(form)-{'file','page_id'} or len(form.multi_items())!=len(form):
                    raise InvalidMedia(400,'invalid_request')
                file=form.get('file')
                if not isinstance(file,UploadFile): raise InvalidMedia(400,'invalid_request')
                filename=(file.filename or '').replace('\\','/').rsplit('/',1)[-1]
                if not 1<=len(filename)<=255 or any(ord(c)<32 for c in filename):
                    raise InvalidMedia(400,'invalid_filename')
                page_id=form.get('page_id')
                if page_id is not None:
                    if not isinstance(page_id,str) or not re.fullmatch('[1-9][0-9]*',page_id):
                        raise InvalidMedia(400,'invalid_request')
                    page_id=int(page_id)
                    if not await asyncio.to_thread(reader.visible,page_id,request.state.request_id):
                        raise InvalidMedia(403,'forbidden')
                data=await file.read(MAX_BYTES+1)
                info=await asyncio.to_thread(process,data,file.content_type)
                return await asyncio.to_thread(store.upload,data,info,filename,page_id,key,request.state.request_id)

    def get_record(media_id):
        try: media_id=str(UUID(media_id))
        except ValueError: raise InvalidMedia(400,'invalid_request') from None
        record=store.get(media_id)
        if not record: raise InvalidMedia(404,'not_found')
        return record

    @app.get('/v2/media/{media_id}')
    def info(media_id:str): return public(get_record(media_id),getattr(settings,'public_url','https://api.bookstack.local'))

    @app.get('/v2/media/{media_id}/content')
    def content(media_id:str):
        record=get_record(media_id)
        return Response(store.binary(record),media_type=record['content_type'],headers={'Cache-Control':'private, no-store'})

    @app.get('/v2/media/{media_id}/thumbnail')
    def thumbnail(media_id:str):
        record=get_record(media_id)
        return Response(store.binary(record,True),media_type='image/png',headers={'Cache-Control':'private, no-store'})

    return app
