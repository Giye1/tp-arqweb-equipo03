import asyncio
import hmac
import re
import time
from contextlib import asynccontextmanager,suppress
from uuid import UUID,uuid4
from fastapi import FastAPI,Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse,Response
from prometheus_client import CollectorRegistry,Counter,Histogram,generate_latest,CONTENT_TYPE_LATEST
from starlette.exceptions import HTTPException
from .config import Settings
from .store import Store,public
from .storage import Storage
from .source import Source
from .runtime import Runtime,logger


def parse_request(body, key):
    if not re.fullmatch(r'[A-Za-z0-9._-]{8,128}',key):
        raise ValueError('Idempotency-Key invalida')
    if not isinstance(body,dict) or set(body)-{'page_id','book_id','format'}:
        raise ValueError('Solicitud invalida')
    if body.get('format') not in ('pdf','markdown'):
        raise ValueError('Formato invalido')
    sources=[kind for kind in ('page','book') if kind+'_id' in body]
    if len(sources)!=1:
        raise ValueError('Indicar pagina o libro')
    kind=sources[0]
    ident=body[kind+'_id']
    if type(ident) is not int or ident<1:
        raise ValueError('ID invalido')
    return {'type':kind,'id':ident},body['format']


def create_app(settings=None,store=None,storage=None,source=None,runtime=None):
    settings=settings or Settings()
    store=store or Store(settings)
    storage=storage or Storage(settings)
    source=source or Source(settings)
    registry=CollectorRegistry()
    count=Counter('http_requests_total','Peticiones HTTP por codigo',['code'],registry=registry)
    duration=Histogram('http_request_duration_seconds','Latencia HTTP',registry=registry)
    runtime=runtime or Runtime(settings,store,source,storage,registry)
    log=logger('export-worker' if settings.role=='worker' else 'export-svc')

    @asynccontextmanager
    async def lifespan(app):
        tasks=[asyncio.create_task(runtime.publisher())]
        if settings.role=='worker':
            tasks.append(asyncio.create_task(runtime.worker()))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task

    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

    def error(request,status,code,message):
        return JSONResponse(status_code=status,content={'error':dict(code=code,message=message,
            request_id=request.state.request_id)})

    @app.middleware('http')
    async def instrument(request,call_next):
        started=time.perf_counter()
        rid=request.headers.get('X-Request-ID','')
        request.state.request_id=rid if re.fullmatch(r'[A-Za-z0-9._-]{1,128}',rid) else uuid4().hex
        try:
            if request.url.path.startswith('/v2/') and not hmac.compare_digest(
                request.headers.get('X-API-Key','').encode(),settings.api_key.encode()):
                response=error(request,401,'unauthorized','Credencial ausente o invalida.')
            else:
                response=await call_next(request)
        except Exception as exc:
            log.error('request_failed',extra={'request_id':request.state.request_id,'error_type':type(exc).__name__})
            response=error(request,503,'service_unavailable','El servicio o una dependencia no esta disponible.')
        count.labels(str(response.status_code)).inc()
        duration.observe(time.perf_counter()-started)
        response.headers['X-Request-ID']=request.state.request_id
        log.info('http_request',extra={'request_id':request.state.request_id})
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):
        return error(request,400,'invalid_request','Solicitud invalida.')

    @app.exception_handler(HTTPException)
    async def http_error(request,exc):
        return error(request,exc.status_code,'not_found','Recurso inexistente.')

    @app.get('/healthz')
    def health():
        return {'status':'ok','service':'export-svc'}

    @app.get('/readyz')
    async def ready(request:Request):
        try:
            await runtime.ping()
        except Exception:
            return error(request,503,'service_unavailable','Una dependencia no esta disponible.')
        return {'status':'ready','service':'export-svc'}

    @app.get('/metrics')
    def metrics():
        return Response(generate_latest(registry),media_type=CONTENT_TYPE_LATEST)

    if settings.role=='api':
        @app.post('/v2/exports')
        async def create(request:Request):
            if len(await request.body())>4096:
                return error(request,400,'invalid_request','Solicitud invalida.')
            try:
                source_spec,fmt=parse_request(await request.json(),request.headers.get('Idempotency-Key',''))
            except (ValueError,TypeError):
                return error(request,400,'invalid_request','Solicitud invalida.')
            try:
                job=await asyncio.to_thread(store.create,source_spec,fmt,request.state.request_id,
                                             request.headers['Idempotency-Key'])
            except ValueError:
                return error(request,400,'invalid_request','La clave de idempotencia corresponde a otra solicitud.')
            return JSONResponse(status_code=202,content=public(job,queued=True),
                                headers={'Location':'/v2/exports/'+job['job_id']})

        @app.get('/v2/exports/{job_id}')
        def get(job_id:str,request:Request):
            try:
                job_id=str(UUID(job_id))
            except ValueError:
                return error(request,400,'invalid_request','job_id invalido.')
            job=store.get(job_id)
            if not job:
                return error(request,404,'not_found','Trabajo inexistente.')
            return public(job)

    return app
