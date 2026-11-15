"""F7-E7 en VM-1: comparar 1 y 3 workers; restaurar una replica en finally."""
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
from uuid import uuid4

MIB = 1024**2
CONTROL_MEMORY = 96*MIB


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def docker(*args, timeout=45):
    r = subprocess.run(['docker', *args], text=True, capture_output=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('Docker '+ ' '.join(args[:3])+': '+r.stderr[-1000:])
    return r.stdout.strip()


def planned_memory(services, replicas):
    total = CONTROL_MEMORY
    for item in services:
        spec = item['Spec']
        memory = spec['TaskTemplate']['Resources']['Limits']['MemoryBytes']
        assert memory > 0, 'Falta limite de memoria.'
        count = replicas if spec['Name'] == 'cna_export_worker' else spec['Mode']['Replicated']['Replicas']
        total += memory*count
    return total


def save_result(folder, result):
    name = 'workers-'+str(result['workers'])+'-'+result['run']
    (folder/(name+'.json')).write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    fields = ['job_id', 'request_id', 'state', 'format', 'created_at', 'updated_at', 'size_bytes',
              'content_type', 'failure_code', 'observed_done_seconds']
    with (folder/(name+'.csv')).open('w', newline='', encoding='utf-8') as out:
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(result['jobs'])
    for file in folder.glob(name+'.*'): os.chmod(file, 0o644)


def main():
    import fcntl
    import pwd
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'arqwebserver', 'Ejecutar con sudo python3 solo en VM-1.'
    lock = open('/run/cna-c2-export.lock', 'a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    helper = Path(__file__).with_name('c2-export-controller.py')
    assert helper.is_file(), 'Copiar ambos scripts en el mismo directorio.'
    assert not docker('service', 'ls', '--filter', 'label=cna.experiment=c2-export', '-q'), 'Existe un controlador de prueba previo; revisar antes de repetir.'
    worker = json.loads(docker('service', 'inspect', 'cna_export_worker'))[0]
    assert worker['Spec']['Mode']['Replicated']['Replicas'] == 1, 'El estado inicial debe ser una replica.'
    node = json.loads(docker('node', 'inspect', 'cna-node1'))[0]
    assert node['Status']['State'] == 'ready'
    service_names = docker('stack', 'services', 'cna', '--format', '{{.Name}}').splitlines()
    services = json.loads(docker('service', 'inspect', *service_names))
    for replicas in (1, 3):
        budget = planned_memory(services, replicas)
        assert budget < node['Description']['Resources']['MemoryBytes'], 'Presupuesto de RAM superior a la memoria visible; no se escala.'
        say('Presupuesto', replicas, 'workers + controlador: %.1f MiB; nodo: %.1f MiB.' % (budget/MIB, node['Description']['Resources']['MemoryBytes']/MIB))
    for secret in ('cna_export_api_key', 'cna_export_redis_password'):
        docker('secret', 'inspect', '--format', '{{.ID}}', secret)
    image = worker['Spec']['TaskTemplate']['ContainerSpec']['Image']
    account = pwd.getpwnam(os.environ.get('SUDO_USER', 'arqweb'))
    folder = Path(account.pw_dir)/'F7-C2-export'
    folder.mkdir(mode=0o755, exist_ok=True)
    os.chown(folder, account.pw_uid, account.pw_gid)
    attempt = uuid4().hex[:12]
    config = 'cna_c2_export_code_'+attempt
    configured, touched = False, False
    active = set()
    results = []

    def interrupt(signum, frame):
        raise KeyboardInterrupt('Interrumpido; se intentara restaurar una replica.')
    for signum in (signal.SIGTERM, signal.SIGHUP): signal.signal(signum, interrupt)
    try:
        docker('config', 'create', config, str(helper))
        configured = True
        for replicas in (1, 3):
            touched = True
            say('FASE F7-E7:', replicas, 'worker(s); misma pagina 3, PDF y 50 trabajos.')
            docker('service', 'update', '--replicas', str(replicas), '--detach=false', 'cna_export_worker', timeout=180)
            print(docker('service', 'ps', '--filter', 'desired-state=running', 'cna_export_worker'), flush=True)
            run = attempt+'w'+str(replicas)
            name = 'cna_c2_export_'+run
            docker('service', 'create', '--name', name, '--label', 'cna.experiment=c2-export',
                   '--constraint', 'node.hostname==cna-node1', '--network', 'cna_backend',
                   '--restart-condition', 'none', '--user', '10001:10001', '--read-only',
                   '--no-healthcheck', '--limit-memory', '96M', '--limit-cpu', '0.25',
                   '--secret', 'source=cna_export_api_key,target=export_api_key',
                   '--secret', 'source=cna_export_redis_password,target=export_redis_password',
                   '--config', 'source='+config+',target=/controller.py',
                   '--env', 'EXPECTED_WORKERS='+str(replicas), '--env', 'C2_RUN_ID='+run,
                   '--entrypoint', 'python', '--no-resolve-image', '--detach=true', image, '-u', '/controller.py')
            active.add(name)
            seen = {'stdout': 0, 'stderr': 0}
            result = None
            job_records = {}
            terminal_seen = False
            deadline = time.monotonic()+720
            with (folder/(run+'-control.txt')).open('w', encoding='utf-8', buffering=1) as logfile:
                while time.monotonic() < deadline:
                    logs = subprocess.run(['docker', 'service', 'logs', '--raw', name], text=True, capture_output=True, timeout=30)
                    if logs.returncode: raise RuntimeError('No se pudo leer el controlador de medicion.')
                    for stream in ('stdout', 'stderr'):
                        lines = getattr(logs, stream).splitlines()
                        for line in lines[seen[stream]:]:
                            if line.startswith('C2_EXPORT_JOB='):
                                row = json.loads(line.split('=', 1)[1])
                                job_records[row['job_id']] = row
                            elif line.startswith('C2_EXPORT_RESULT='):
                                result = json.loads(line.split('=', 1)[1])
                                assert result['workers'] == replicas and result['run'] == run
                                assert len(job_records) == result['total'], 'Faltan registros de trabajos del controlador.'
                                result['jobs'] = list(job_records.values())
                                save_result(folder, result)
                                say('Resultado detallado guardado:', folder/('workers-'+str(replicas)+'-'+run+'.json'))
                            else:
                                print(line, flush=True)
                                logfile.write(line+'\n')
                        seen[stream] = len(lines)
                    tasks = [json.loads(line) for line in docker('service', 'ps', '--format', '{{json .}}', name).splitlines()]
                    state = tasks[0]['CurrentState'].split()[0].lower() if tasks else 'new'
                    if state in ('complete', 'failed', 'rejected'):
                        # Consultar otra vez para no perder la ultima linea emitida justo antes de terminar.
                        if terminal_seen:
                            assert state == 'complete' and result is not None, 'Controlador no completo; revisar salida y resultados parciales.'
                            break
                        terminal_seen = True
                    time.sleep(3)
                else: raise RuntimeError('Tiempo maximo de controlador agotado; se restaura una replica.')
            assert result['states'].get('done') == 50 and not result['states'].get('failed'), 'No completar comparacion con fallos ocultos.'
            results.append(result)
            docker('service', 'rm', name)
            active.discard(name)
    finally:
        for name in active:
            try: docker('service', 'rm', name)
            except Exception: say('Revisar limpieza del controlador:', name)
        if touched:
            say('Restaurando export-worker a una replica...')
            docker('service', 'update', '--replicas', '1', '--detach=false', 'cna_export_worker', timeout=180)
        if configured:
            for _ in range(10):
                try:
                    docker('config', 'rm', config)
                    break
                except Exception: time.sleep(2)
    assert len(results) == 2
    assert json.loads(docker('service', 'inspect', 'cna_export_worker'))[0]['Spec']['Mode']['Replicated']['Replicas'] == 1
    print('RESUMEN PARA CAPTURA F7-E7 - EXPORTACION', flush=True)
    print('Workers  Jobs  Done  Failed  Segundos cohorte  Jobs/min normalizados  Done observado <=60s', flush=True)
    for row in results:
        print('%-8s %-5s %-5s %-7s %-17.3f %-23.2f %s' % (row['workers'], row['total'],
              row['states'].get('done', 0), row['states'].get('failed', 0), row['seconds'],
              row['done_per_minute_normalized'], row['done_observed_in_first_60s']), flush=True)
    say('Jobs/min = completados / duracion de la cohorte * 60; no es una medicion sostenida de un minuto.')
    say('Transporte: API privada overlay; la comparacion de busquedas F7-E6 uso HTTPS por gateway.')
    say('PASS F7-E7: 50 exportaciones con 1 worker y 50 con 3, colas drenadas; una replica restaurada.')
    say('Resultados publicables:', folder)


if __name__ == '__main__': main()
