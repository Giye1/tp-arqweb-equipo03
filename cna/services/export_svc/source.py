import ssl
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler
from urllib.error import HTTPError


class SourceError(Exception):
    def __init__(self, code, retry=False):
        self.code,self.retry=code,retry
        super().__init__(code)


class Source:
    def __init__(self, settings):
        self.settings=settings
        context=ssl.create_default_context(cafile=str(settings.bookstack_ca))
        self.opener=build_opener(ProxyHandler({}),HTTPSHandler(context=context))

    def ping(self):
        req=Request(self.settings.bookstack_url+'/api/pages?count=1',headers={
            'Authorization':'Token '+self.settings.bookstack_token,'X-Request-ID':'export-readiness'})
        with self.opener.open(req,timeout=self.settings.api_timeout):
            pass

    def fetch(self, job):
        kind=job['source']['type']
        entity_id=int(job['source']['id'])
        fmt=job['format']
        if kind not in ('page','book') or fmt not in ('pdf','markdown') or entity_id<1:
            raise SourceError('invalid_source')
        path=f'/api/{kind}s/{entity_id}/export/{fmt}'
        req=Request(self.settings.bookstack_url+path,headers={
            'Authorization':'Token '+self.settings.bookstack_token,'X-Request-ID':job['request_id']})
        try:
            with self.opener.open(req,timeout=self.settings.api_timeout) as response:
                data=response.read(self.settings.max_export_bytes+1)
                content_type=response.headers.get_content_type()
        except HTTPError as exc:
            raise SourceError('source_forbidden' if exc.code==403 else 'source_not_found' if exc.code==404
                              else 'source_unavailable',retry=exc.code>=500) from None
        except (OSError,TimeoutError):
            raise SourceError('source_unavailable',retry=True) from None
        if not data or len(data)>self.settings.max_export_bytes:
            raise SourceError('invalid_export_size')
        if fmt=='pdf' and not data.startswith(b'%PDF-'):
            raise SourceError('invalid_pdf')
        if fmt=='markdown' and content_type not in ('text/plain','text/markdown','application/octet-stream'):
            raise SourceError('invalid_markdown')
        return data
