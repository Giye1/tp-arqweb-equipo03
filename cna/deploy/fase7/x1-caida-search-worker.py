"""C1/X1, F7-E1: docker kill real de S1 y recuperacion automatica.

Ejecutar manualmente con sudo python3 en cna-node1. Solo biblioteca estandar.
"""
import concurrent.futures
from datetime import datetime, timezone
import http.client
import json
import os
import socket
import ssl
import subprocess
import time

SERVICE = 'cna_search'
VM1_IP = '192.168.145.129'  # Direccion host-only verificada en Fase 6.
QUERY = '/v2/search?q=beta&entity_type=page'


def stamp():
    return datetime.now(timezone.utc).isoformat()


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True, timeout=15).strip()


def containers():
    return docker('ps', '--filter', 'label=com.docker.swarm.service.name='+SERVICE, '-q').split()


def inspect(cid):
    return json.loads(docker('inspect', cid))[0]


def main():
    if os.geteuid() != 0 or socket.gethostname().split('.')[0] != 'cna-node1':
        raise SystemExit('Ejecutar con sudo python3 solo en VM-2 cna-node1.')
    ids = containers()
    assert len(ids) == 1, 'Se necesita exactamente una tarea S1 activa antes del ensayo.'
    original = ids[0]
    initial = inspect(original)
    assert (initial.get('State', {}).get('Health') or {}).get('Status') == 'healthy', 'S1 no esta healthy; no se ejecuta docker kill.'
    before_ready = subprocess.run(['docker', 'exec', original, 'python', '-c',
        "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/readyz',timeout=3); assert r.status==200"],
        capture_output=True, text=True, timeout=8)
    assert before_ready.returncode == 0, 'S1 no esta ready; no se ejecuta docker kill.'
    key = docker('exec', original, 'cat', '/run/secrets/search_api_key')
    ca = docker('exec', original, 'cat', '/run/configs/bookstack-ca.crt')
    context = ssl.create_default_context(cadata=ca)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3

    class Connection(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection((VM1_IP, 443), timeout=self.timeout)
            self.sock = context.wrap_socket(raw, server_hostname=self.host)

    def probe(host, path, authenticated=False):
        connection = Connection(host, timeout=3, context=context)
        try:
            headers = {'X-API-Key': key} if authenticated else {}
            connection.request('GET', path, headers=headers)
            response = connection.getresponse()
            body = response.read()
            return dict(status=response.status, headers={k.lower(): v for k, v in response.getheaders()},
                        body=body, at=time.monotonic())
        except (OSError, http.client.HTTPException) as error:
            return dict(status=0, headers={}, body=b'', at=time.monotonic(), error=type(error).__name__)
        finally:
            connection.close()

    def valid_search(result):
        if result['status'] != 200:
            return False
        try:
            body = json.loads(result['body'])
            return body.get('query') == 'beta' and isinstance(body.get('items'), list)
        except (ValueError, AttributeError):
            return False

    print('Nodo:', socket.gethostname(), flush=True)
    print(stamp(), flush=True)
    print('C1/X1 - F7-E1 / P49', flush=True)
    print('Hipotesis: matar S1 produce 503 JSON en busqueda, sin impedir login de BookStack;', flush=True)
    print('Swarm crea otro contenedor y la busqueda vuelve a HTTP 200 automaticamente.', flush=True)
    print('MTTR HTTP: desde invocacion de docker kill hasta fin de la primera consulta 200 valida', flush=True)
    print('con contenedor de reemplazo. Se mide con reloj monotonic; incluye el tiempo del comando.', flush=True)
    native = probe('bookstack.local', '/login')
    search = probe('api.bookstack.local', QUERY, True)
    print('ANTES: login HTTP', native['status'], '; busqueda HTTP', search['status'], flush=True)
    assert native['status'] == 200 and valid_search(search), 'Estado inicial no valido; no se ejecuta docker kill.'
    print('TLS 1.3; CA y nombres verificados. Credencial solo en memoria, sin imprimir.', flush=True)
    print('Contenedor original:', original, '; tarea:', initial['Config']['Labels'].get('com.docker.swarm.task.name'), flush=True)
    print(stamp(), 'COMANDO: sudo docker kill', original, flush=True)
    started = time.monotonic()
    docker('kill', original)
    print(stamp(), 'docker kill terminado; no se ordena ningun reinicio manual.', flush=True)
    failures = []
    unavailable = None
    recovered_at = None
    replacement = None
    samples = 0
    deadline = started + 180
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        while time.monotonic() < deadline:
            fn = pool.submit(probe, 'bookstack.local', '/login')
            fs = pool.submit(probe, 'api.bookstack.local', QUERY, True)
            native, search = fn.result(), fs.result()
            samples += 1
            print(stamp(), 't=%.3fs' % (search['at']-started),
                  'login=%s' % native['status'], 'search=%s' % search['status'], flush=True)
            if native['status'] != 200:
                failures.append(native['status'])
            if search['status'] == 503 and unavailable is None:
                try:
                    body = json.loads(search['body'])
                    valid = ('application/json' in search['headers'].get('content-type', '')
                             and body['error']['code'] == 'service_unavailable'
                             and bool(body['error']['request_id'])
                             and body['error']['request_id'] == search['headers'].get('x-request-id'))
                except (ValueError, KeyError, TypeError):
                    body, valid = {}, False
                unavailable = valid
                print('503 observado:', json.dumps(body, ensure_ascii=False), flush=True)
            if valid_search(search):
                current = containers()
                if len(current) == 1 and current[0] != original:
                    replacement = current[0]
                    if recovered_at is None:
                        recovered_at = search['at']
                        print('Disponibilidad HTTP recuperada: %.3f s desde docker kill.' % (recovered_at-started), flush=True)
                    state = inspect(replacement)
                    if (state.get('State', {}).get('Health') or {}).get('Status') == 'healthy':
                        ready = subprocess.run(['docker', 'exec', replacement, 'python', '-c',
                            "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/readyz',timeout=3); assert r.status==200"],
                            capture_output=True, text=True, timeout=8)
                        if ready.returncode == 0:
                            print('Contenedor nuevo:', replacement, '; tarea:', state['Config']['Labels'].get('com.docker.swarm.task.name'), flush=True)
                            print('Reemplazo healthy y /readyz HTTP 200 a los %.3f s.' % (time.monotonic()-started), flush=True)
                            break
            time.sleep(0.5)
        else:
            raise RuntimeError('S1 no se recupero automaticamente en 180 s. No se ejecutaron reinicios manuales.')
    assert not failures, 'BookStack no mantuvo HTTP 200 en todas las muestras; registrar resultado fallido.'
    assert unavailable is True, 'No se verifico un 503 JSON uniforme durante la caida; X1 no se declara aprobado.'
    assert replacement and recovered_at is not None
    print('RESULTADO: login HTTP 200 en %d muestras posteriores al fallo.' % samples, flush=True)
    print('MTTR_HTTP_SEGUNDOS=%.3f' % (recovered_at-started), flush=True)
    print(stamp(), flush=True)
    print('PASS X1 / F7-E1: docker kill real, 503 JSON, monolito disponible y recreacion automatica.', flush=True)
    print('No se modificaron configuraciones, replicas, imagenes ni contenido de BookStack.', flush=True)


if __name__ == '__main__':
    main()
