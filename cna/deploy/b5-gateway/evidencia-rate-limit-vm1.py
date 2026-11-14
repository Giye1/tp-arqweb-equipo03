"""F6-E14/E15: configuracion y respuesta 429 real; no cambia servicios."""
import concurrent.futures
import collections
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import time
from datetime import datetime, timezone


def main():
    if os.geteuid() != 0 or socket.gethostname().split('.')[0] != 'arqwebserver':
        raise SystemExit('Ejecutar con sudo python3 solo en VM-1 arqwebserver.')
    print('Nodo:', socket.gethostname(), flush=True)
    print(datetime.now(timezone.utc).isoformat(), flush=True)
    print('F6-E14: nginx -t y server block actual', flush=True)
    subprocess.run(['nginx', '-t'], check=True)
    print(Path('/etc/nginx/conf.d/cna-api.conf').read_text(), flush=True)
    context = ssl.create_default_context(cafile='/etc/ssl/certs/bookstack.crt')
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3

    class Gateway(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection(('127.0.0.1', 443), timeout=self.timeout)
            self.sock = context.wrap_socket(raw, server_hostname='api.bookstack.local')

    def request(_):
        connection = Gateway('api.bookstack.local', timeout=15, context=context)
        try:
            connection.request('GET', '/v2/search?q=beta')
            response = connection.getresponse()
            body = response.read()
            return response.status, dict(response.getheaders()), body
        except (OSError, http.client.HTTPException) as exc:
            return 'error', {}, type(exc).__name__.encode()
        finally:
            connection.close()

    print('F6-E15: 100 GET concurrentes a /v2/search, 32 hilos, sin credenciales.', flush=True)
    print('Las solicitudes admitidas pueden responder 401; se verifica el 429 del gateway.', flush=True)
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(request, range(100)))
    counts = collections.Counter(row[0] for row in results)
    print('Resultados HTTP:', dict(counts), flush=True)
    print('Duracion segundos:', round(time.monotonic() - start, 3), flush=True)
    limited = [row for row in results if row[0] == 429]
    assert limited, 'No se observo HTTP 429; revisar la salida antes de aprobar F6-E15.'
    _, headers, body = limited[0]
    headers = {key.lower(): value for key, value in headers.items()}
    payload = json.loads(body)
    assert 'application/json' in headers.get('content-type', '')
    assert payload['error']['code'] == 'rate_limited'
    assert payload['error']['request_id'] == headers.get('x-request-id')
    assert headers.get('strict-transport-security')
    print('Ejemplo: HTTP 429; Content-Type:', headers.get('content-type'), flush=True)
    print('X-Request-ID:', headers.get('x-request-id'), flush=True)
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    print(datetime.now(timezone.utc).isoformat(), flush=True)
    print('PASS F6-E14/F6-E15: nginx -t correcto y rechazo 429 JSON real con correlacion.', flush=True)
    print('No se detuvieron servicios ni se modificaron configuraciones o datos.', flush=True)


if __name__ == '__main__':
    main()
