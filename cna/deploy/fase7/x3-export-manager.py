"""Ejecutar con sudo python3 en VM-1; restaura una replica incluso si falla X3."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
from uuid import uuid4


def docker(*args, timeout=40):
    result = subprocess.run(['docker', *args], text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError('Docker '+ ' '.join(args[:3])+': '+result.stderr.strip()[:1000])
    return result.stdout.strip()


def main():
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'arqwebserver', 'Ejecutar con sudo python3 en VM-1.'
    helper = Path(__file__).with_name('x3-export-controller.py')
    assert helper.is_file(), 'Copiar ambos scripts al mismo directorio.'
    spec = json.loads(docker('service', 'inspect', 'cna_export_worker'))[0]['Spec']
    assert spec['Mode']['Replicated']['Replicas'] == 1, 'Se requiere una replica inicial de S3 worker.'
    assert json.loads(docker('node', 'inspect', 'cna-node1'))[0]['Status']['State'] == 'ready'
    assert not docker('service', 'ls', '--filter', 'label=cna.experiment=x3', '-q'), 'Ya hay un ensayo X3 activo.'
    image = spec['TaskTemplate']['ContainerSpec']['Image']
    attempt = uuid4().hex[:12]
    config, service = 'cna_x3_code_'+attempt, 'cna_x3_control_'+attempt
    configured = created = scaled = False

    def interrupt(signum, frame):
        raise KeyboardInterrupt('X3 interrumpido; restaurando una replica.')

    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    try:
        docker('config', 'create', config, str(helper))
        configured = True
        scaled = True
        print('Preparando dos workers con la imagen existente; al salir se restaura uno.', flush=True)
        docker('service', 'update', '--replicas', '2', '--detach=false', 'cna_export_worker', timeout=180)
        docker('service', 'create', '--name', service, '--label', 'cna.experiment=x3',
               '--constraint', 'node.hostname==cna-node1', '--network', 'cna_backend',
               '--restart-condition', 'none', '--user', '0', '--read-only', '--no-healthcheck',
               '--limit-memory', '128M', '--limit-cpu', '0.25',
               '--mount', 'type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock,readonly',
               '--config', 'source='+config+',target=/x3.py', '--entrypoint', 'python',
               '--no-resolve-image', '--detach=true', image, '-u', '/x3.py', timeout=60)
        created = True
        deadline = time.monotonic()+480
        while time.monotonic() < deadline:
            rows = [json.loads(line) for line in docker('service', 'ps', '--format', '{{json .}}', service).splitlines()]
            if rows and rows[0]['CurrentState'].split()[0].lower() in ('complete', 'failed', 'rejected'):
                # Docker can deliver stdout and stderr on separate pipes. Preserve both.
                logs = subprocess.run(['docker', 'service', 'logs', '--raw', service], text=True, capture_output=True, timeout=30)
                print(logs.stdout, end='', flush=True)
                print(logs.stderr, end='', flush=True)
                assert logs.returncode == 0 and 'PASS X3 / F7-E3:' in logs.stdout and rows[0]['CurrentState'].lower().startswith('complete'), 'X3 no completo; revisar la salida anterior.'
                break
            print('X3 en ejecucion: esperando el fallo y la recuperacion automatica...', flush=True)
            time.sleep(10)
        else:
            raise RuntimeError('Tiempo maximo X3 agotado; se restaura una replica.')
    finally:
        if created:
            try:
                docker('service', 'rm', service)
            except RuntimeError:
                print('Revisar limpieza del controlador temporal:', service, flush=True)
        if scaled:
            print('Restaurando S3 worker a una replica...', flush=True)
            docker('service', 'update', '--replicas', '1', '--detach=false', 'cna_export_worker', timeout=180)
        if configured:
            for _ in range(10):
                try:
                    docker('config', 'rm', config)
                    break
                except RuntimeError:
                    time.sleep(2)
        print('S3 worker: una replica. No se cambiaron imagenes, secretos ni contenido de BookStack.', flush=True)


if __name__ == '__main__':
    main()
