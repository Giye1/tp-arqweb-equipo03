"""F7-E5/X5 en VM-2. Retardo solo en namespace S1 hacia VM-1 TCP/443."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import ssl
import subprocess
import sys
import time

VM1 = '192.168.145.129'
IMAGE = 'cna-search-svc:1.0.1-1544840-379b3b71c79e'
WIDTH = 8
WATCHDOG = r'''
import os, subprocess, sys, time
pid, iface, net = sys.argv[1:]
time.sleep(180)
try:
    if os.readlink('/proc/'+pid+'/ns/net') == net:
        cmd=['nsenter','-t',pid,'-n','tc']
        shown=subprocess.check_output(cmd+['qdisc','show','dev',iface],text=True)
        if 'qdisc prio 7a00:' in shown:
            subprocess.run(cmd+['qdisc','del','dev',iface,'root'],check=True)
            print('WATCHDOG X5: retardo retirado por limite de 180 s.',flush=True)
except (OSError,subprocess.SubprocessError): pass
'''


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def command(*args, timeout=15):
    r = subprocess.run(args, text=True, capture_output=True, timeout=timeout,
                       env=dict(os.environ, LC_ALL='C'))
    if r.returncode:
        raise RuntimeError('Comando '+ ' '.join(args[:3])+': '+r.stderr[-900:])
    return r.stdout.strip()


def metric_values(text):
    result = {}
    for line in text.splitlines():
        if line.startswith(('bookstack_calls_in_flight ', 'bookstack_calls_limit ', 'bookstack_circuit_state ')):
            key, value = line.split()
            result[key] = float(value)
    assert len(result) == 3, 'Faltan metricas de resiliencia de S1.'
    return result


def parse_logs(text):
    result = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get('message', '').startswith('bookstack_'):
            result.append(row)
    return result


def netem_plan(ns, iface):
    assert len(ns) == 4 and ns[:2] == ['nsenter', '-t'] and ns[2].isdigit() and int(ns[2]) > 0 and ns[3] == '-n'
    assert re.fullmatch(r'eth[0-9]+', iface), 'Interfaz fuera del contenedor.'
    prefix = ns+['tc']
    return [prefix+['qdisc', 'add', 'dev', iface, 'root', 'handle', '7a00:',
                    'prio', 'bands', '3', 'priomap']+['0']*16,
            prefix+['qdisc', 'add', 'dev', iface, 'parent', '7a00:3', 'handle',
                    '7a10:', 'netem', 'delay', '2000ms'],
            prefix+['filter', 'add', 'dev', iface, 'protocol', 'ip', 'parent', '7a00:',
                    'prio', '1', 'u32', 'match', 'ip', 'dst', VM1+'/32', 'match', 'ip',
                    'protocol', '6', '0xff', 'match', 'ip', 'dport', '443', '0xffff', 'flowid', '7a00:3']]


def main():
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'cna-node1', 'Ejecutar con sudo python3 solo en VM-2.'
    ids = command('docker', 'ps', '--filter', 'label=com.docker.swarm.service.name=cna_search', '-q').split()
    assert len(ids) == 1
    cid = ids[0]
    info = json.loads(command('docker', 'inspect', cid))[0]
    assert info['Config']['Image'] == IMAGE
    deadline = time.monotonic()+80
    while info['State'].get('Health', {}).get('Status') != 'healthy':
        assert time.monotonic() < deadline, 'S1 no quedo healthy; no se aplica retardo.'
        say('Esperando healthcheck inicial de S1...')
        time.sleep(2)
        info = json.loads(command('docker', 'inspect', cid))[0]
    pid = str(info['State']['Pid'])
    net = os.readlink('/proc/'+pid+'/ns/net')
    ns = ['nsenter', '-t', pid, '-n']
    route = json.loads(command(*ns, 'ip', '-j', 'route', 'get', VM1))[0]
    iface, source = route['dev'], route['prefsrc']
    assert re.fullmatch(r'eth[0-9]+', iface), 'Interfaz inesperada; no se toca la red.'
    qdiscs = json.loads(command(*ns, 'tc', '-j', 'qdisc', 'show', 'dev', iface))
    assert qdiscs and all(row['kind'] == 'noqueue' for row in qdiscs), 'Hay qdisc previo; no se reemplaza.'
    settings = json.loads(command('docker', 'exec', cid, 'python', '-c',
        "import json; from search_svc.config import Settings; s=Settings(); print(json.dumps({k:getattr(s,k) for k in ('api_timeout','api_max_attempts','api_backoff_seconds','api_concurrency','circuit_failures','circuit_reset_seconds','reconcile_seconds')}))"))
    assert settings == dict(api_timeout=1, api_max_attempts=3, api_backoff_seconds=.5,
                            api_concurrency=2, circuit_failures=2, circuit_reset_seconds=10,
                            reconcile_seconds=3600), 'Primero ejecutar el perfil X5 en VM-1.'
    key = command('docker', 'exec', cid, 'cat', '/run/secrets/search_api_key')
    ca = command('docker', 'exec', cid, 'cat', '/run/configs/bookstack-ca.crt')
    context = ssl.create_default_context(cadata=ca)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3

    class Gateway(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection((VM1, 443), timeout=self.timeout)
            self.sock = context.wrap_socket(raw, server_hostname=self.host)

    def request(host, path, authenticated=False):
        started = time.monotonic()
        c = Gateway(host, timeout=10, context=context)
        try:
            c.request('GET', path, headers={'X-API-Key': key} if authenticated else {})
            r = c.getresponse()
            body = r.read()
            return dict(code=r.status, body=body, request_id=r.getheader('X-Request-ID'),
                        content_type=r.getheader('Content-Type', ''), seconds=time.monotonic()-started)
        finally:
            c.close()

    def local(path):
        c = http.client.HTTPConnection(source, 8000, timeout=2)
        started = time.monotonic()
        try:
            c.request('GET', path)
            r = c.getresponse()
            data = r.read()
            assert r.status == 200, 'Sonda local '+path+' no devuelve 200.'
            return data.decode(), time.monotonic()-started
        finally:
            c.close()

    def query():
        return request('api.bookstack.local', '/v2/search?q=beta&entity_type=page', True)

    def successful(row):
        if row['code'] != 200: return False
        body = json.loads(row['body'])
        return body.get('query') == 'beta' and any(item.get('entity_id') == 3 for item in body.get('items', []))

    observations, results = [], []
    def observe(label):
        health, seconds = local('/healthz')
        assert json.loads(health).get('status') == 'ok'
        values = metric_values(local('/metrics')[0])
        assert values['bookstack_calls_limit'] == 2
        assert 0 <= values['bookstack_calls_in_flight'] <= 2
        native = request('bookstack.local', '/login')
        assert native['code'] == 200, 'BookStack nativo dejo de responder HTTP 200.'
        threads = len(list(Path('/proc/'+pid+'/task').iterdir()))
        observations.append(dict(threads=threads, health_seconds=seconds, **values))
        say(label, 'healthz=200 login=200', 'threads='+str(threads), json.dumps(values))
        return values

    say('X5 / F7-E5: tc netem 2000 ms solo en S1 hacia BookStack TCP/443.')
    say('Contenedor:', cid, '; interfaz:', iface, '; IP:', source, '; perfil:', json.dumps(settings))
    assert successful(query()), 'La pagina 3/beta debe encontrarse antes del retardo.'
    assert json.loads(local('/readyz')[0])['status'] == 'ready'
    initial = observe('ANTES')
    assert initial['bookstack_circuit_state'] == 0
    since = datetime.now(timezone.utc).isoformat()
    applied, watchdog, removed_at = False, None, None

    def cleanup():
        nonlocal applied, removed_at
        if applied:
            assert os.readlink('/proc/'+pid+'/ns/net') == net, 'Cambio el namespace; revisar limpieza.'
            shown = command(*ns, 'tc', 'qdisc', 'show', 'dev', iface)
            if 'qdisc prio 7a00:' in shown:
                command(*ns, 'tc', 'qdisc', 'del', 'dev', iface, 'root')
            assert all(row['kind'] == 'noqueue' for row in json.loads(command(*ns, 'tc', '-j', 'qdisc', 'show', 'dev', iface)))
            removed_at = time.monotonic()
            applied = False
            say('RETARDO RETIRADO: interfaz restaurada a noqueue.')
        if watchdog is not None and watchdog.poll() is None:
            watchdog.terminate()
            watchdog.wait(timeout=5)

    def interrupt(signum, frame):
        raise KeyboardInterrupt('Interrumpido; retirando netem.')

    for signum in (signal.SIGTERM, signal.SIGHUP): signal.signal(signum, interrupt)
    try:
        commands = netem_plan(ns, iface)
        command(*commands[0])
        applied = True
        watchdog = subprocess.Popen([sys.executable, '-u', '-c', WATCHDOG, pid, iface, net])
        for args in commands[1:]: command(*args)
        say('NETEM ACTIVO:', command(*ns, 'tc', 'qdisc', 'show', 'dev', iface))
        say('FILTRO:', command(*ns, 'tc', 'filter', 'show', 'dev', iface))
        with ThreadPoolExecutor(max_workers=WIDTH) as pool:
            calls = [pool.submit(query) for _ in range(WIDTH)]
            while not all(call.done() for call in calls):
                observe('DURANTE')
                time.sleep(.3)
            results = [call.result() for call in calls]
        state = observe('DESPUES DE OCHO CONSULTAS')
        assert state['bookstack_circuit_state'] == 1, 'No se observo circuito abierto.'
        for row in results:
            assert row['code'] == 503 and 'application/json' in row['content_type'], 'Respuesta distinta de 503 JSON; revisar sin atribuirlo al circuito.'
            error = json.loads(row['body'])['error']
            assert error['code'] == 'service_unavailable' and error['request_id'] == row['request_id']
        fast = query()
        assert fast['code'] == 503 and fast['seconds'] < 2, 'No se verifico rechazo rapido con circuito abierto.'
        say('Circuito abierto: gateway HTTP 503 en %.3f s.' % fast['seconds'])
        stats = command(*ns, 'tc', '-s', 'qdisc', 'show', 'dev', iface)
        say('CONTADORES NETEM:', stats)
        section = stats.split('qdisc netem 7a10:', 1)
        assert len(section) == 2
        packets = re.search(r'Sent\s+\d+\s+bytes\s+(\d+)\s+pkt', section[1])
        assert packets and int(packets[1]) > 0, 'No se confirmaron paquetes afectados por netem.'
    finally:
        cleanup()
    # Ningun reinicio: esperar la prueba semiabierta y la recuperacion real.
    deadline = time.monotonic()+90
    recovered = None
    while time.monotonic() < deadline:
        row = query()
        values = observe('RECUPERACION')
        if successful(row) and values['bookstack_circuit_state'] == 0:
            try:
                if json.loads(local('/readyz')[0])['status'] == 'ready':
                    recovered = time.monotonic()-removed_at
                    break
            except (OSError, AssertionError):
                pass
        time.sleep(1)
    assert recovered is not None, 'S1 no confirma recuperacion por gateway, circuito y readyz.'
    current = command('docker', 'ps', '--filter', 'label=com.docker.swarm.service.name=cna_search', '-q').split()
    assert current == [cid], 'Cambio el contenedor durante el ensayo.'
    r = subprocess.run(['docker', 'logs', '--since', since, '--tail', '1000', cid], text=True, capture_output=True, timeout=15)
    assert r.returncode == 0
    logs = parse_logs(r.stdout+'\n'+r.stderr)
    request_ids = {row['request_id'] for row in results}
    timed = [row for row in logs if row.get('message') == 'bookstack_attempt_failed'
             and row.get('error_type') == 'TimeoutError' and row.get('request_id') in request_ids]
    retries = [row for row in logs if row.get('message') == 'bookstack_retry_backoff' and row.get('request_id') in request_ids]
    assert any({row.get('attempt') for row in timed if row['request_id'] == rid} >= {1, 2, 3}
               and {row.get('backoff_seconds') for row in retries if row['request_id'] == rid} >= {.5, 1}
               for rid in request_ids), 'Faltan tres timeouts y backoff 0.5/1 s de una misma consulta real.'
    kinds = {row['message'] for row in logs}
    assert {'bookstack_concurrency_rejected', 'bookstack_circuit_open', 'bookstack_circuit_rejected',
            'bookstack_circuit_half_open', 'bookstack_circuit_closed'} <= kinds, 'Faltan transiciones reales del circuito.'
    peak = max(row['threads'] for row in observations)
    assert peak <= observations[0]['threads']+WIDTH*2, 'Crecimiento de hilos superior al margen del ensayo; revisar saturacion.'
    assert max(row['health_seconds'] for row in observations) < 2, 'La sonda de vida se bloqueo durante el retardo.'
    say('LOGS REALES DE RESILIENCIA (sin credenciales):')
    for row in logs: print(json.dumps(row, ensure_ascii=False), flush=True)
    say('Muestras healthz/login 200:', len(observations), '; llamadas admitidas maximas:',
        max(row['bookstack_calls_in_flight'] for row in observations), '; limite: 2.')
    say('Hilos del proceso antes/maximo/despues:', observations[0]['threads'], peak, observations[-1]['threads'])
    say('Alcance: ocho consultas concurrentes, rechazo del exceso y sondas responsivas; no es una prueba de rendimiento C2.')
    say('RECUPERACION_TRAS_RETIRAR_NETEM_SEGUNDOS=%.3f' % recovered)
    say('PASS X5 / F7-E5: netem real 2 s, timeout, backoff exponencial, circuito y concurrencia limitada; recuperacion sin reiniciar S1.')
    say('AHORA volver a VM-1 y escribir RESTAURAR en x5-perfil-manager.py para restaurar el perfil temporal.')


if __name__ == '__main__':
    main()
