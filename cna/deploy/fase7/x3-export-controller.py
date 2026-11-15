"""Control temporal de X3 sobre VM-2. Solo biblioteca estandar; no imprime secretos."""
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import socket
import ssl
import struct
import time
from uuid import uuid4


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def demux(data):
    output = bytearray()
    while data:
        if len(data) < 8 or data[0] not in (0, 1, 2) or data[1:4] != b'\0\0\0':
            raise RuntimeError('Trama Docker inesperada.')
        size = struct.unpack('>I', data[4:8])[0]
        if len(data) < 8 + size:
            raise RuntimeError('Trama Docker incompleta.')
        output.extend(data[8:8+size])
        data = data[8+size:]
    return output.decode()


class Engine(http.client.HTTPConnection):
    def __init__(self):
        super().__init__('localhost', timeout=15)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect('/var/run/docker.sock')


def engine(method, path, body=None, binary=False):
    connection = Engine()
    try:
        connection.request(method, '/v1.45'+path,
                           json.dumps(body).encode() if body is not None else None,
                           {'Content-Type': 'application/json'})
        response = connection.getresponse()
        data = response.read()
        if response.status not in (200, 201, 204):
            raise RuntimeError('Docker %s %s HTTP %s' % (method, path.split('?')[0], response.status))
        return data if binary else (json.loads(data) if data else None)
    finally:
        connection.close()


def execute(cid, command):
    item = engine('POST', '/containers/'+cid+'/exec',
                  dict(AttachStdout=True, AttachStderr=True, Tty=False, Cmd=command))
    data = engine('POST', '/exec/'+item['Id']+'/start', dict(Detach=False, Tty=False), binary=True)
    result = engine('GET', '/exec/'+item['Id']+'/json')
    assert result['ExitCode'] == 0, 'Fallo una lectura dentro del contenedor; no se imprime su contenido.'
    return demux(data).strip()


def containers(service):
    return [row for row in engine('GET', '/containers/json')
            if row['Labels'].get('com.docker.swarm.service.name') == service]


def only(service):
    rows = containers(service)
    assert len(rows) == 1, 'Se esperaba un contenedor activo de '+service
    return rows[0]['Id']


def matching_log(cid, since, message, request_id):
    raw = engine('GET', '/containers/'+cid+'/logs?stdout=1&stderr=1&tail=200&since='+str(since), binary=True)
    for line in demux(raw).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('message') == message and row.get('request_id') == request_id:
            return True
    return False


def main():
    node = engine('GET', '/info')
    assert node['Name'] == 'cna-node1', 'Control X3 permitido solo en VM-2.'
    say('F7-E3 / X3: muerte de worker durante una exportacion PDF real.')
    memory = {line.split(':')[0]: int(line.split()[1])*1024
              for line in Path('/proc/meminfo').read_text().splitlines()
              if line.startswith(('MemTotal:', 'MemAvailable:'))}
    caps = [engine('GET', '/containers/'+row['Id']+'/json')['HostConfig']['Memory']
            for row in engine('GET', '/containers/json')]
    assert all(caps) and sum(caps) < memory['MemTotal'], 'Limites de contenedores ausentes o superiores a RAM.'
    assert memory['MemAvailable'] >= 256*1024**2, 'RAM disponible insuficiente para iniciar el ensayo.'
    say('Limites activos MiB:', round(sum(caps)/1024**2), '; RAM disponible MiB:', round(memory['MemAvailable']/1024**2))
    api, redis = only('cna_export'), only('cna_export_redis')
    deadline = time.monotonic()+100
    while True:
        workers = containers('cna_export_worker')
        if len(workers) == 2 and all(engine('GET', '/containers/'+w['Id']+'/json')
                                    ['State'].get('Health', {}).get('Status') == 'healthy' for w in workers):
            break
        assert time.monotonic() < deadline, 'No hay dos workers healthy; no se crea el job.'
        time.sleep(2)
    worker_ids = [w['Id'] for w in workers]
    key = execute(api, ['cat', '/run/secrets/export_api_key'])
    token = execute(api, ['cat', '/run/secrets/bookstack_token'])
    ca = execute(api, ['cat', '/run/configs/bookstack-ca.crt'])
    tls = ssl.create_default_context(cadata=ca)
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3

    class HTTPS(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection(('192.168.145.129', 443), timeout=self.timeout)
            self.sock = tls.wrap_socket(raw, server_hostname=self.host)

    def request_json(host, method, path, payload=None):
        connection = HTTPS(host, timeout=25, context=tls)
        headers = ({'Authorization': 'Token '+token} if host == 'bookstack.local'
                   else {'X-API-Key': key})
        if method == 'POST':
            headers.update({'Content-Type': 'application/json', 'Idempotency-Key': 'X3-'+uuid4().hex})
        try:
            connection.request(method, path, json.dumps(payload).encode() if payload is not None else None, headers)
            response = connection.getresponse()
            data = response.read()
            assert response.status in (200, 202), 'HTTP inesperado: '+str(response.status)
            return response.status, json.loads(data), response.getheader('X-Request-ID')
        finally:
            connection.close()

    def r(*args):
        command = ['/bin/sh', '-ec',
                   'export REDISCLI_AUTH="$(cat /run/secrets/export_redis_password)"; exec redis-cli -2 --json "$@"',
                   '--', *args]
        return json.loads(execute(redis, command))

    groups = r('XINFO', 'GROUPS', 'export:jobs')
    group = next(dict(zip(row[::2], row[1::2])) for row in groups
                 if dict(zip(row[::2], row[1::2])).get('name') == 'export-workers-v1')
    assert group['pending'] == 0 and group.get('lag') == 0, 'Hay otros jobs pendientes; no se inicia X3.'
    books, offset = [], 0
    while True:
        _, page, _ = request_json('bookstack.local', 'GET', '/api/books?count=100&offset='+str(offset))
        books.extend(book for book in page['data'] if book['name'] == 'Pruebas CNA')
        offset += len(page['data'])
        if offset >= page['total']:
            break
        assert page['data'] and offset < 5000, 'Paginacion inesperada.'
    assert len(books) == 1, 'Se requiere un unico libro Pruebas CNA visible.'
    since = int(time.time())-1
    status, job, request_id = request_json('api.bookstack.local', 'POST', '/v2/exports',
                                 {'book_id': books[0]['id'], 'format': 'pdf'})
    assert status == 202 and request_id
    jid = job['job_id']
    say('POST HTTP 202; job_id:', jid, '; libro:', books[0]['id'], '; request_id:', request_id)
    deadline = time.monotonic()+45
    target = None
    while time.monotonic() < deadline and target is None:
        for cid in worker_ids:
            if matching_log(cid, since, 'job_running', request_id):
                target = cid
                break
        if target is None:
            time.sleep(.1)
    assert target, 'No se identifico job_running; no se mata ningun contenedor.'
    _, running, _ = request_json('api.bookstack.local', 'GET', '/v2/exports/'+jid)
    assert running['state'] == 'running', 'Job ya termino; ensayo no valido y no se induce fallo.'
    before = json.loads(r('GET', 'export:job:'+jid))
    assert before['state'] == 'running'
    started = time.monotonic()
    engine('POST', '/containers/'+target+'/kill?signal=SIGKILL')
    say('SIGKILL real por Docker Engine; worker:', target[:12], '; estado previo: running.')
    after = json.loads(r('GET', 'export:job:'+jid))
    assert after['state'] == 'running', 'El job termino antes del fallo; no declarar PASS.'
    entries = r('XREVRANGE', 'export:jobs', '+', '-', 'COUNT', '100')
    mids = [mid for mid, fields in entries if dict(zip(fields[::2], fields[1::2])).get('job_id') == jid]
    assert len(mids) == 1
    mid = mids[0]
    pending = r('XPENDING', 'export:jobs', 'export-workers-v1', mid, mid, '1')
    assert len(pending) == 1, 'El mensaje no quedo pendiente.'
    say('Mensaje pendiente:', mid, '; entregas:', pending[0][3], '; intentos job:', after['attempts'])
    say('Esperando reclamacion automatica de la cola; la reserva configurada suele ser de 120 s.')
    deadline = started+300
    while time.monotonic() < deadline:
        time.sleep(2)
        _, current, _ = request_json('api.bookstack.local', 'GET', '/v2/exports/'+jid)
        say('t=%.3fs' % (time.monotonic()-started), 'job:', current['state'])
        if current['state'] in ('done', 'failed'):
            break
    elapsed = time.monotonic()-started
    final = json.loads(r('GET', 'export:job:'+jid))
    assert final['state'] == 'done' and final['attempts'] >= 2, 'El job no se recupero correctamente.'
    assert final['owner'] != before['owner'], 'No cambio el propietario del job.'
    assert not r('XPENDING', 'export:jobs', 'export-workers-v1', mid, mid, '1'), 'Falta ACK del mensaje.'
    completed_by = []
    for _ in range(10):
        completed_by = [row['Id'] for row in containers('cna_export_worker')
                        if row['Id'] != target and matching_log(row['Id'], since, 'job_done', request_id)]
        if completed_by:
            break
        time.sleep(.2)
    assert len(completed_by) == 1, 'No se confirmo job_done en otro contenedor.'
    assert final['file']['size_bytes'] > 0 and final['file']['object_key'] == jid+'.pdf'
    say('Worker que completo:', completed_by[0][:12], '; intentos:', final['attempts'], '; mensaje sin pendientes: ACK confirmado.')
    say('Objeto:', final['file']['object_key'], '; bytes:', final['file']['size_bytes'])
    say('RECUPERACION_CONFIRMADA_SEGUNDOS=%.3f' % elapsed)
    say('Medida desde SIGKILL hasta observar done por gateway; incluye espera de reclamacion y muestreo.')
    say('PASS X3 / F7-E3: job running interrumpido, recuperado por otro worker y terminado sin quedar bloqueado.')


if __name__ == '__main__':
    main()
