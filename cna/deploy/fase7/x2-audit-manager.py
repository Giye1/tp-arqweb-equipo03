"""C1/X2-F7-E2: 20 ediciones nativas durante 120 s sin auditoria.

Ejecutar con sudo python3 en VM-1. Token de prueba por getpass, solo en memoria.
"""
import argparse
from datetime import datetime, timezone
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from uuid import uuid4


def stamp():
    return datetime.now(timezone.utc).isoformat()


def docker(*args, timeout=30):
    try:
        return subprocess.check_output(['docker', *args], text=True, timeout=timeout,
                                       stderr=subprocess.PIPE).strip()
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or '').strip()[:1200]
        raise RuntimeError('Docker '+ ' '.join(args[:3]) + ': ' + detail) from None


def audit_tasks():
    output = docker('service', 'ps', '--no-trunc', '--format', '{{json .}}', 'cna_audit')
    return [json.loads(line) for line in output.splitlines() if line.strip()]


def wait_audit_stopped(timeout=30):
    # Consultar el servicio de nuevo: no depender de un task ID historico.
    terminal = {'shutdown', 'complete', 'failed', 'rejected', 'remove'}
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        rows = audit_tasks()
        unfinished = [row for row in rows
                      if (row.get('CurrentState', '').split() or ['unknown'])[0].lower() not in terminal]
        if not unfinished:
            return
        time.sleep(0.5)
    raise RuntimeError('S2 conserva tareas no terminadas; no se inicia la ventana de 120 s.')


def existing_pages(rows, book_id):
    groups = {}
    for page in rows:
        match = re.fullmatch(r'X2-([0-9a-f]{12})-([0-9]{2})', page.get('name', ''))
        if page.get('book_id') != book_id or not match or page.get('draft'):
            continue
        groups.setdefault(match[1], []).append((int(match[2]), page))
    complete = []
    for group, items in groups.items():
        if (len(items) == 20 and {index for index, _ in items} == set(range(1, 21))
                and len({page['id'] for _, page in items}) == 20):
            complete.append((group, [dict(id=page['id'], name=page['name'])
                                     for _, page in sorted(items, key=lambda item: item[0])]))
    assert len(complete) == 1, ('No se encontro un unico grupo completo de 20 paginas X2 en el libro. '
                                'No se crean ni modifican paginas en modo --reuse-existing.')
    return complete[0]


def main():
    parser = argparse.ArgumentParser(description='Experimento X2 de auditoria durable.')
    parser.add_argument('--reuse-existing', action='store_true',
                        help='Reutilizar un unico grupo de 20 paginas X2 aun sin editar.')
    args = parser.parse_args()
    if os.geteuid() != 0 or socket.gethostname().split('.')[0] != 'arqwebserver':
        raise SystemExit('Ejecutar con sudo python3 solo en VM-1 arqwebserver.')
    helper = Path(__file__).with_name('x2-durable-observer.py')
    assert helper.is_file(), 'Falta copiar x2-durable-observer.py junto a este script.'
    service = json.loads(docker('service', 'inspect', 'cna_audit'))[0]
    assert service['Spec']['Mode']['Replicated']['Replicas'] == 1, 'S2 debe tener una replica antes del ensayo.'
    assert json.loads(docker('node', 'inspect', 'cna-node1'))[0]['Status']['State'] == 'ready'
    for secret in ['cna_audit_db_password', 'cna_audit_api_key', 'cna_nats_token']:
        docker('secret', 'inspect', '--format', '{{.ID}}', secret)
    image = service['Spec']['TaskTemplate']['ContainerSpec']['Image']
    attempt = uuid4().hex[:12]
    run = attempt
    configs, jobs = [], set()
    state = dict(paused=False, resume_at=None, resume_error=None)
    lock = threading.Lock()
    timer = None

    def restore():
        with lock:
            if not state['paused']:
                return
            state['resume_at'] = time.monotonic()
            try:
                docker('service', 'update', '--replicas', '1', '--detach=true', 'cna_audit', timeout=45)
                state['paused'] = False
                print(stamp(), 'Restauracion de S2 solicitada: una replica.', flush=True)
            except Exception as error:
                state['resume_error'] = type(error).__name__

    def make_config(prefix, path):
        name = 'cna_x2_'+attempt+'_'+prefix
        docker('config', 'create', name, str(path))
        configs.append(name)
        return name

    def interrupt(signum, frame):
        raise KeyboardInterrupt('Experimento interrumpido; se intentara restaurar S2.')

    for signum in [signal.SIGTERM, signal.SIGHUP]:
        signal.signal(signum, interrupt)

    print('Nodo:', socket.gethostname(), flush=True)
    print(stamp(), 'C1/X2 - F7-E2 / P50; ensayo:', run, flush=True)
    print('Hipotesis: 20 ediciones reales quedan pendientes durante 120 s sin S2 y se registran sin perdida al volver.', flush=True)
    print('Se reutilizara un grupo de 20 paginas X2 ya creadas.' if args.reuse_existing
          else 'Se crearan 20 paginas nuevas X2 en el libro Pruebas CNA; no se borran paginas.', flush=True)
    token_id = getpass.getpass('Token ID de pruebas-x2 (oculto): ').strip()
    token_secret = getpass.getpass('Token Secret (oculto): ').strip()
    assert re.fullmatch(r'[A-Za-z0-9._-]+', token_id) and re.fullmatch(r'[A-Za-z0-9._-]+', token_secret), 'Formato de token inesperado.'
    credential = 'Token '+token_id+':'+token_secret
    del token_id, token_secret
    tls = ssl.create_default_context(cafile='/etc/ssl/certs/bookstack.crt')
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3

    class Native(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection(('127.0.0.1', 443), timeout=self.timeout)
            self.sock = tls.wrap_socket(raw, server_hostname='bookstack.local')

    def api(method, path, payload=None):
        connection = Native('bookstack.local', timeout=8, context=tls)
        try:
            headers = {'Authorization': credential, 'X-Request-ID': 'X2-'+run}
            content = None
            if payload is not None:
                headers['Content-Type'] = 'application/json'
                content = json.dumps(payload).encode()
            connection.request(method, path, body=content, headers=headers)
            response = connection.getresponse()
            body = response.read()
            if response.status not in (200, 201):
                raise RuntimeError('BookStack %s %s: HTTP %s. Revisar permiso API/creacion/edicion; no se reintenta la escritura.'
                                   % (method, path, response.status))
            return json.loads(body)
        finally:
            connection.close()

    with tempfile.TemporaryDirectory(prefix='cna-x2-', dir='/run') as work:
        work = Path(work)
        try:
            books, offset = [], 0
            while True:
                result = api('GET', '/api/books?count=100&offset='+str(offset))
                books += [book for book in result['data'] if book['name'] == 'Pruebas CNA']
                offset += len(result['data'])
                if offset >= result['total']:
                    break
                assert result['data'] and offset < 5000, 'Paginacion inesperada.'
            assert len(books) == 1, 'Se necesita un unico libro visible llamado Pruebas CNA.'
            book_id = books[0]['id']
            print('Libro verificado por API:', books[0]['name'], '; ID:', book_id, flush=True)
            pages = []
            if args.reuse_existing:
                catalog, offset = [], 0
                while True:
                    result = api('GET', '/api/pages?count=100&offset='+str(offset))
                    catalog.extend(result['data'])
                    offset += len(result['data'])
                    if offset >= result['total']:
                        break
                    assert result['data'] and offset < 5000, 'Paginacion inesperada.'
                run, pages = existing_pages(catalog, book_id)
                print('Grupo de paginas existente:', run, '; intento nuevo:', attempt, flush=True)
                for index, page in enumerate(pages, 1):
                    detail = api('GET', '/api/pages/'+str(page['id']))
                    html = detail.get('raw_html') or detail.get('html', '')
                    assert detail['book_id'] == book_id
                    assert 'Preparacion del ensayo X2 '+run in html and 'estado editado' not in html, (
                        'La pagina %s no conserva el estado inicial; no se pausa S2.' % page['id'])
                    print('Preparacion: pagina %s/20 existente verificada; ID=%s' % (index, page['id']), flush=True)
            else:
                for index in range(1, 21):
                    name = 'X2-'+run+'-'+str(index).zfill(2)
                    page = api('POST', '/api/pages', dict(book_id=book_id, name=name,
                        html='<p>Preparacion del ensayo X2 '+run+', pagina '+str(index)+'.</p>'))
                    assert isinstance(page['id'], int) and page['name'] == name
                    pages.append(dict(id=page['id'], name=name))
                    print('Preparacion: pagina %s/20 creada; ID=%s' % (index, page['id']), flush=True)
            plan = dict(run_id=run, page_ids=[page['id'] for page in pages])
            assert len(set(plan['page_ids'])) == 20
            code_config = make_config('observer', helper)

            def observe(mode, plan):
                path = work/(mode+'.json')
                path.write_text(json.dumps(plan))
                plan_config = make_config(mode, path)
                name = 'cna_x2_'+attempt+'_'+mode
                job = docker('service', 'create', '--detach=true', '--no-resolve-image', '--name', name,
                    '--constraint', 'node.hostname==cna-node1', '--restart-condition', 'none',
                    '--network', 'cna_backend', '--read-only', '--no-healthcheck', '--limit-memory', '128M', '--limit-cpu', '0.25',
                    '--secret', 'source=cna_audit_db_password,target=audit_db_password',
                    '--secret', 'source=cna_audit_api_key,target=audit_api_key',
                    '--secret', 'source=cna_nats_token,target=nats_token',
                    '--env', 'SERVICE_API_KEY_FILE=/run/secrets/audit_api_key',
                    '--env', 'PYTHONPATH=/app',
                    '--env', 'PGHOST=postgres', '--env', 'PGDATABASE=audit_db', '--env', 'PGUSER=audit_owner',
                    '--env', 'PGPASSWORD_FILE=/run/secrets/audit_db_password',
                    '--env', 'NATS_URL=nats://nats:4222', '--env', 'NATS_TOKEN_FILE=/run/secrets/nats_token',
                    '--config', 'source='+code_config+',target=/observe.py,mode=0444',
                    '--config', 'source='+plan_config+',target=/plan.json,mode=0444',
                    '--entrypoint', 'python', image, '-u', '/observe.py', mode)
                jobs.add(job)
                deadline = time.monotonic()+155
                complete = False
                while time.monotonic() < deadline:
                    tasks = docker('service', 'ps', '--no-trunc', '--format', '{{.ID}}', job).splitlines()
                    if tasks:
                        status = json.loads(docker('inspect', '--type', 'task', tasks[0]))[0]['Status']['State']
                        if status == 'complete':
                            complete = True
                            break
                        if status in {'failed', 'rejected', 'shutdown'}:
                            break
                    time.sleep(1)
                log_result = subprocess.run(['docker', 'service', 'logs', '--raw', job],
                                            capture_output=True, text=True, timeout=30)
                logs = log_result.stdout + log_result.stderr
                print(logs, flush=True)
                assert log_result.returncode == 0, 'No fue posible leer el registro del observador.'
                assert complete, 'El observador '+mode+' no termino correctamente; revisar salida.'
                outputs = [line.removeprefix('X2_RESULT=') for line in logs.splitlines() if line.startswith('X2_RESULT=')]
                assert len(outputs) == 1
                result = json.loads(outputs[0])
                docker('service', 'rm', job)
                jobs.remove(job)
                return result

            baseline = observe('baseline', plan)
            plan['base_seq'] = baseline['base_seq']
            print('ANTES: 20 creaciones registradas; consumidor durable sin mensajes pendientes. Secuencia:', plan['base_seq'], flush=True)
            original_tasks = [row for row in audit_tasks() if row.get('DesiredState', '').lower() == 'running']
            assert len(original_tasks) == 1 and original_tasks[0].get('CurrentState', '').startswith('Running '), (
                'S2 todavia no tiene una tarea Running; no se pausa el servicio.')
            state['paused'] = True
            docker('service', 'update', '--replicas', '0', '--detach=false', 'cna_audit', timeout=60)
            wait_audit_stopped()
            offline_at = time.monotonic()
            print(stamp(), 'S2 DETENIDO. Inicio de ventana de 120 s.', flush=True)
            timer = threading.Timer(120, restore)
            timer.start()
            for index, page in enumerate(pages, 1):
                assert time.monotonic()-offline_at < 100 and state['paused'], 'Se agoto la ventana para editar las 20 paginas; no se declara PASS.'
                updated = api('PUT', '/api/pages/'+str(page['id']),
                    dict(html='<p>Edicion real X2 '+run+', pagina '+str(index)+', estado editado.</p>'))
                assert updated['id'] == page['id']
                assert 'estado editado' in updated.get('html', '')
                assert state['paused'], 'S2 volvio antes de completar las ediciones.'
                print(stamp(), 'DURANTE: edicion %s/20 HTTP 200; page_id=%s' % (index, page['id']), flush=True)
            pending = observe('pending', plan)
            assert state['paused'] and state['resume_at'] is None, 'La observacion de pendientes no termino antes de reactivar S2.'
            assert pending['recorded_before_resume'] == 0
            plan['expected_events'] = pending['expected_events']
            print('DURANTE: 20 eventos reales en JetStream, 20 paginas distintas, 0 registros de esos eventos en auditoria.', flush=True)
            for item in plan['expected_events']:
                print('PENDIENTE: page_id=%s event_id=%s seq=%s request_id=%s' % (
                    item['event']['payload']['page_id'], item['event']['event_id'], item['seq'], item['event']['request_id']), flush=True)
            print('Esperando que se cumplan los 120 s completos...', flush=True)
            timer.join(timeout=170)
            assert not state['paused'] and state['resume_at'] is not None, 'No se logro restaurar S2; ejecutar sudo docker service scale cna_audit=1.'
            offline_seconds = state['resume_at']-offline_at
            assert offline_seconds >= 120
            print('Duracion de pausa hasta solicitud de reactivacion: %.3f s.' % offline_seconds, flush=True)
            recovered = observe('recovered', plan)
            recovery_seconds = time.monotonic()-state['resume_at']
            assert recovered['processed'] == 20 and recovered['missing'] == 0
            print('DESPUES: 20/20 eventos confirmados en PostgreSQL, request_id y actor coincidentes; cero perdidos.', flush=True)
            print('Cola durable: pendientes=%s; sin ACK=%s; ACK floor=%s' % (
                recovered['pending'], recovered['ack_pending'], recovered['ack_floor']), flush=True)
            print('RECUPERACION_CONFIRMADA_SEGUNDOS=%.3f' % recovery_seconds, flush=True)
            print('Medida desde solicitud de reactivar S2 hasta confirmar los 20 registros y ACK; incluye arranque del observador.', flush=True)
            print(stamp(), flush=True)
            print('PASS X2 / F7-E2 / CA-6: S2 detenido 120 s, 20 paginas editadas, 20 eventos recuperados, cero perdida.', flush=True)
            print('Las paginas de prueba quedan identificadas por X2-'+run+'. Token temporal solo en memoria.', flush=True)
        finally:
            if timer:
                timer.cancel()
                timer.join(timeout=50)
            restore()
            if state['paused']:
                print('REVISAR RESTAURACION: sudo docker service scale cna_audit=1', flush=True)
            for job in list(jobs):
                subprocess.run(['docker', 'service', 'rm', job], capture_output=True, timeout=20)
            for config in reversed(configs):
                subprocess.run(['docker', 'config', 'rm', config], capture_output=True, timeout=20)


if __name__ == '__main__':
    main()
