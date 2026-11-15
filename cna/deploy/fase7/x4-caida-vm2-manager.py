"""F7-E4/X4: ejecutar en VM-1 y apagar/encender SOLO VM-2 desde VMware."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from uuid import uuid4

SERVICES = {'cna_'+name for name in ('search', 'audit', 'bridge', 'export',
            'export_worker', 'media', 'postgres', 'nats', 'export_redis', 'minio')}
PORTS = {'search': 8081, 'audit': 8082, 'export': 8083, 'media': 8084, 'bridge': 8085}
# Este observador hace solo GET al socket Docker; no reinicia contenedores.
SNAPSHOT = r'''
import http.client, json, socket, time
from pathlib import Path
EXPECTED={'cna_'+name for name in ('search','audit','bridge','export','export_worker','media','postgres','nats','export_redis','minio')}
class Connection(http.client.HTTPConnection):
    def __init__(self): super().__init__('localhost',timeout=5)
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect('/var/run/docker.sock')
def get(path):
    c=Connection()
    try:
        c.request('GET','/v1.45'+path)
        r=c.getresponse(); data=r.read()
        assert r.status==200, 'Docker GET fallo'
        return json.loads(data)
    finally: c.close()
assert get('/info')['Name']=='cna-node1'
deadline=time.monotonic()+240
while time.monotonic()<deadline:
    groups={name:[] for name in EXPECTED}
    for row in get('/containers/json'):
        name=row.get('Labels',{}).get('com.docker.swarm.service.name')
        if name in groups:
            item=get('/containers/'+row['Id']+'/json')
            groups[name].append({'id':row['Id'],'health':item['State'].get('Health',{}).get('Status')})
    if all(len(rows)==1 and rows[0]['health']=='healthy' for rows in groups.values()):
        result={'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                'containers':{name:rows[0] for name,rows in groups.items()}}
        print('X4_SNAPSHOT='+json.dumps(result),flush=True)
        break
    time.sleep(3)
else: raise RuntimeError('No hay diez contenedores healthy en 240 s.')
'''


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def docker(*args, timeout=20):
    r = subprocess.run(['docker', *args], text=True, capture_output=True, timeout=timeout)
    assert r.returncode == 0, 'Docker '+ ' '.join(args[:3])+': '+r.stderr.strip()[:800]
    return r.stdout.strip()


def tasks_running(rows):
    return (len(rows) == 1 and rows[0].get('Node') == 'cna-node1'
            and rows[0].get('CurrentState', '').startswith('Running '))


def recovery_complete(after, mark, running, codes):
    return bool(after and 'at' in mark and running
                and set(codes) == set(PORTS) and all(code == 200 for code in codes.values()))


def main():
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'arqwebserver', 'Ejecutar con sudo python3 solo en VM-1.'
    node = lambda: json.loads(docker('node', 'inspect', 'cna-node1'))[0]
    assert node()['Status']['State'] == 'ready', 'VM-2 debe comenzar Ready.'
    assert not docker('service', 'ls', '--filter', 'label=cna.experiment=x4', '-q'), 'Ya existe un observador X4.'
    specs = json.loads(docker('service', 'inspect', *sorted(SERVICES)))
    assert all(s['Spec']['Mode']['Replicated']['Replicas'] == 1 for s in specs), 'Se necesita una replica por servicio.'
    original_specs = {s['Spec']['Name']: s['Spec'] for s in specs}
    image = next(s['Spec']['TaskTemplate']['ContainerSpec']['Image'] for s in specs if s['Spec']['Name'] == 'cna_audit')
    context = ssl.create_default_context(cafile='/etc/ssl/certs/bookstack.crt')
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3

    class Native(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection(('127.0.0.1', 443), timeout=self.timeout)
            self.sock = context.wrap_socket(raw, server_hostname='bookstack.local')

    def probe(port=None):
        c = Native('bookstack.local', context=context, timeout=3) if port is None else http.client.HTTPConnection('192.168.145.130', port, timeout=2)
        try:
            c.request('GET', '/login' if port is None else '/readyz')
            r = c.getresponse()
            data = r.read()
            if port is not None and r.status == 200:
                assert json.loads(data).get('status') == 'ready'
            return r.status
        except (OSError, http.client.HTTPException, ValueError, AssertionError):
            return 0
        finally:
            c.close()

    failures, sample_count = [], 0
    def native_sample(label):
        nonlocal sample_count
        code = probe()
        sample_count += 1
        if code != 200:
            failures.append(code)
        say(label, 'BookStack /login HTTP', code)
        return code

    def ready_services(pool):
        futures = {name: pool.submit(probe, port) for name, port in PORTS.items()}
        return {name: task.result() for name, task in futures.items()}

    attempt = uuid4().hex[:12]
    config = 'cna_x4_code_'+attempt
    jobs = set()
    configured = False
    def start_snapshot():
        name = 'cna_x4_observe_'+uuid4().hex[:12]
        docker('service', 'create', '--name', name, '--label', 'cna.experiment=x4',
               '--constraint', 'node.hostname==cna-node1', '--restart-condition', 'none',
               '--user', '0', '--read-only', '--no-healthcheck', '--limit-memory', '64M', '--limit-cpu', '0.1',
               '--mount', 'type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock,readonly',
               '--config', 'source='+config+',target=/observe.py', '--entrypoint', 'python',
               '--no-resolve-image', '--detach=true', image, '-u', '/observe.py', timeout=40)
        jobs.add(name)
        return name

    def snapshot_result(name):
        rows = [json.loads(line) for line in docker('service', 'ps', '--format', '{{json .}}', name).splitlines()]
        if not rows or rows[0]['CurrentState'].split()[0].lower() not in ('complete', 'failed', 'rejected'):
            return None
        logs = subprocess.run(['docker', 'service', 'logs', '--raw', name], text=True, capture_output=True, timeout=20)
        lines = [line for line in logs.stdout.splitlines() if line.startswith('X4_SNAPSHOT=')]
        if not lines or not rows[0]['CurrentState'].lower().startswith('complete'):
            raise RuntimeError('Observador X4 fallo: '+(logs.stderr+logs.stdout)[-1800:])
        result = json.loads(lines[-1].split('=', 1)[1])
        docker('service', 'rm', name)
        jobs.discard(name)
        return result

    say('F7-E4 / X4 / CA-5: apagar VM-2, mantener monolito y recuperar servicios sin reinicio manual.')
    say('El script solo observa; apagar y encender cna-node1 se hace desde VMware.')
    with tempfile.TemporaryDirectory(prefix='cna-x4-', dir='/run') as folder, ThreadPoolExecutor(max_workers=5) as pool:
        path = Path(folder)/'observe.py'
        path.write_text(SNAPSHOT)
        try:
            docker('config', 'create', config, str(path))
            configured = True
            assert native_sample('ANTES') == 200
            assert all(code == 200 for code in ready_services(pool).values()), 'Dependencias no listas antes de X4.'
            job = start_snapshot()
            before = None
            deadline = time.monotonic()+280
            while before is None and time.monotonic() < deadline:
                before = snapshot_result(job)
                if before is None: time.sleep(3)
            assert before, 'No se obtuvo el estado inicial.'
            say('ANTES: diez contenedores healthy; boot_id VM-2:', before['boot_id'])
            input('PREPARADO. Presiona Enter para iniciar la observacion; luego apaga SOLO cna-node1 desde VMware. ')
            say('AHORA: VMware > cna-node1 > Apagar sistema invitado. VM-1 debe seguir encendida. No suspender VM-2.')
            deadline = time.monotonic()+600
            down_at = None
            while time.monotonic() < deadline:
                native_sample('OBSERVACION')
                state = node()['Status']['State']
                codes = ready_services(pool)
                say('Nodo VM-2:', state, '; readyz:', json.dumps(codes))
                if state == 'down' and all(code != 200 for code in codes.values()):
                    down_at = time.monotonic()
                    break
                time.sleep(2)
            assert down_at is not None, 'No se observo VM-2 Down con servicios inaccesibles.'
            say('CAIDA CONFIRMADA: nodo Down; servicios privados inaccesibles; observacion del monolito continua.')
            for _ in range(3):
                native_sample('DURANTE VM-2 DOWN')
                time.sleep(2)
            mark = {}
            def mark_power_on():
                input('Presiona Enter AQUI y enseguida encende SOLO cna-node1 en VMware. ')
                mark['at'] = time.monotonic()
                say('Marca previa al encendido registrada. AHORA encende cna-node1 en VMware; no ejecutar comandos Docker.')
            threading.Thread(target=mark_power_on, daemon=True).start()
            job, after, converged = None, None, False
            deadline = time.monotonic()+900
            while time.monotonic() < deadline:
                native_sample('RECUPERACION')
                state = node()['Status']['State']
                codes = ready_services(pool)
                running = True
                if state == 'ready':
                    for name in sorted(SERVICES):
                        rows = [json.loads(line) for line in docker('service', 'ps', '--filter', 'desired-state=running', '--format', '{{json .}}', name).splitlines()]
                        if not tasks_running(rows): running = False
                else:
                    running = False
                say('Nodo VM-2:', state, '; readyz:', json.dumps(codes), '; diez tareas Running:', running)
                if job is None and running and all(code == 200 for code in codes.values()):
                    job = start_snapshot()
                if job and after is None:
                    after = snapshot_result(job)
                if recovery_complete(after, mark, running, codes):
                    converged = True
                    break
                time.sleep(3)
            assert converged, 'No se confirmo recuperacion completa con cinco readyz 200 y diez tareas Running, o falta marca de encendido.'
            finished = time.monotonic()
            assert after['boot_id'] != before['boot_id'], 'No cambio boot_id; no se acredita apagado/encendido de VM-2.'
            assert not failures, 'BookStack no mantuvo 200 en todas las muestras: registrar fallo.'
            final_specs = json.loads(docker('service', 'inspect', *sorted(SERVICES)))
            assert all(s['Spec'] == original_specs[s['Spec']['Name']] for s in final_specs), 'Cambio una especificacion de los servicios durante X4.'
            say('DESPUES: nuevo boot_id:', after['boot_id'])
            for name in sorted(after['containers']):
                say(name, after['containers'][name]['id'][:12], 'healthy')
            say('MONOLITO_HTTP_200_MUESTRAS=', sample_count)
            say('RECUPERACION_DESDE_MARCA_PREVIA_ENCENDIDO_SEGUNDOS=%.3f' % (finished-mark['at']))
            say('Medicion desde Enter previo al encendido manual hasta confirmar diez healthy y cinco readyz 200; incluye demora humana, muestreo y observador.')
            say('VENTANA_DOWN_HASTA_CONVERGENCIA_SEGUNDOS=%.3f' % (finished-down_at))
            say('PASS X4 / F7-E4 / CA-5: VM-2 reiniciada, BookStack disponible y diez servicios recuperados sin intervencion manual en Docker.')
        finally:
            for name in list(jobs):
                try: docker('service', 'rm', name)
                except Exception: say('Revisar limpieza del observador:', name)
            if configured:
                for _ in range(10):
                    try:
                        docker('config', 'rm', config)
                        break
                    except Exception: time.sleep(2)


if __name__ == '__main__':
    main()
