import json
from audit_svc import telemetry
import logging
import http.client
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler


LOG = logging.getLogger('search-svc')


class CircuitOpen(RuntimeError):
    pass


class UpstreamBusy(RuntimeError):
    pass


class UpstreamUnavailable(RuntimeError):
    pass


class Reader:
    def __init__(self, settings):
        self.settings = settings
        context = ssl.create_default_context(cafile=str(settings.bookstack_ca))
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        self._clock, self._sleep = time.monotonic, time.sleep
        self._lock = threading.Lock()
        self._active = self._failures = self._epoch = 0
        self._state, self._until = 'closed', 0.0

    def snapshot(self):
        with self._lock:
            return dict(state=self._state, in_flight=self._active,
                        limit=self.settings.api_concurrency, failures=self._failures)

    def _admit(self, request_id):
        with self._lock:
            if self._state == 'half_open' or (self._state == 'open' and self._clock() < self._until):
                LOG.warning('bookstack_circuit_rejected', extra={'request_id': request_id})
                raise CircuitOpen('BookStack circuit open')
            if self._active >= self.settings.api_concurrency:
                LOG.warning('bookstack_concurrency_rejected', extra={'request_id': request_id,
                            'in_flight': self._active, 'limit': self.settings.api_concurrency})
                raise UpstreamBusy('BookStack concurrency limit reached')
            if self._state == 'open':
                self._state = 'half_open'
                self._epoch += 1
                LOG.info('bookstack_circuit_half_open', extra={'request_id': request_id})
            self._active += 1
            return self._epoch, self._state == 'half_open'

    def _success(self, epoch, request_id):
        with self._lock:
            if epoch == self._epoch:
                changed = self._state != 'closed'
                self._state, self._failures = 'closed', 0
                if changed:
                    LOG.info('bookstack_circuit_closed', extra={'request_id': request_id})

    def _failure(self, epoch, probe, request_id):
        with self._lock:
            if epoch != self._epoch:
                return
            self._failures += 1
            if probe or self._failures >= self.settings.circuit_failures:
                self._state, self._until = 'open', self._clock()+self.settings.circuit_reset_seconds
                self._epoch += 1
                LOG.warning('bookstack_circuit_open', extra={'request_id': request_id,
                            'backoff_seconds': self.settings.circuit_reset_seconds})

    def get(self, path, request_id, missing_ok=False):
        if request_id in ('search-readiness', 'search-initial-index', 'search-reconcile'):
            return self._get(path, request_id, missing_ok)
        with telemetry.operation('search-svc', 'bookstack.rest.read',
                attributes={'request_id': request_id, 'http.request.method': 'GET',
                            'server.address': 'bookstack.local', 'url.path': path.split('?', 1)[0]},
                kind=telemetry.SpanKind.CLIENT):
            return self._get(path, request_id, missing_ok)

    def _get(self, path, request_id, missing_ok=False):
        request = Request(self.settings.bookstack_url + path, headers={
            'Authorization': 'Token ' + self.settings.bookstack_token,
            'Accept': 'application/json', 'X-Request-ID': request_id, **telemetry.carrier(),
        })
        epoch, probe = self._admit(request_id)
        try:
            attempts = 1 if probe else self.settings.api_max_attempts
            for attempt in range(1, attempts+1):
                started = self._clock()
                try:
                    with self.opener.open(request, timeout=self.settings.api_timeout) as response:
                        data = json.loads(response.read())
                    self._success(epoch, request_id)
                    return data
                except HTTPError as exc:
                    code = exc.code
                    exc.close()
                    if missing_ok and code in (403, 404):
                        self._success(epoch, request_id)
                        return None
                    if code != 429 and not 500 <= code <= 599:
                        self._success(epoch, request_id)
                        raise RuntimeError(f'BookStack HTTP {code}') from None
                    error_type = 'HTTP'+str(code)
                except (URLError, OSError, http.client.HTTPException) as exc:
                    reason = exc.reason if isinstance(exc, URLError) else exc
                    if isinstance(reason, ssl.SSLCertVerificationError):
                        self._failure(epoch, probe, request_id)
                        raise UpstreamUnavailable('BookStack TLS verification failed') from None
                    error_type = 'TimeoutError' if isinstance(reason, TimeoutError) else type(reason).__name__
                except ValueError:
                    self._failure(epoch, probe, request_id)
                    raise UpstreamUnavailable('BookStack invalid JSON response') from None
                LOG.warning('bookstack_attempt_failed', extra={'request_id': request_id,
                            'attempt': attempt, 'error_type': error_type,
                            'elapsed_seconds': round(self._clock()-started, 3)})
                if attempt == attempts:
                    self._failure(epoch, probe, request_id)
                    raise UpstreamUnavailable('BookStack temporarily unavailable') from None
                delay = self.settings.api_backoff_seconds * 2**(attempt-1)
                LOG.info('bookstack_retry_backoff', extra={'request_id': request_id,
                         'attempt': attempt, 'backoff_seconds': delay})
                self._sleep(delay)
                # Otra llamada pudo abrir el circuito mientras esta esperaba.
                with self._lock:
                    if epoch != self._epoch:
                        raise CircuitOpen('BookStack circuit changed during retry')
        finally:
            with self._lock:
                self._active -= 1

    def listing(self, kind, request_id):
        offset = 0
        while True:
            listing = self.get(f'/api/{kind}?count={self.settings.page_size}&offset={offset}', request_id)
            rows, total = listing['data'], listing['total']
            if not isinstance(rows, list) or not isinstance(total, int) or total < 0:
                raise ValueError('Respuesta paginada invalida')
            if not rows and offset < total:
                raise RuntimeError('Catalogo cambio durante paginacion; reintentar')
            yield from rows
            offset += len(rows)
            if offset >= total:
                return

    def detail(self, kind, entity_id, request_id):
        if kind not in ('page', 'book') or int(entity_id) < 1:
            raise ValueError('Entidad invalida')
        return self.get(f'/api/{kind}s/{int(entity_id)}', request_id, missing_ok=True)

    def ping(self, request_id):
        self.get('/api/pages?count=1&offset=0', request_id)
