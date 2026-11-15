"""Actualización secuencial de tres servicios; no borra datos ni lee secretos."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, Request, build_opener

ENDPOINT = 'http://192.168.145.129:9088/v1/traces'
SERVICES = [('cna_bridge', 'BRIDGE_IMAGE', 8085, 'event-bridge'),
            ('cna_audit', 'AUDIT_IMAGE', 8082, 'audit-svc'),
            ('cna_search', 'SEARCH_IMAGE', 8081, 'search-svc')]


def docker(*args, **kwargs):
    return subprocess.check_output(['docker', *args], text=True, timeout=30, **kwargs).strip()


def read_json(url):
    with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
        return json.load(response)


def wait_ready(port, name, seconds=120):
    until = time.monotonic()+seconds
    iteration = 0
    while time.monotonic() < until:
        try:
            status = read_json('http://192.168.145.130:'+str(port)+'/readyz')
            if status.get('status') == 'ready' and status.get('service') == name:
                print(name+': /readyz HTTP 200, dependencias listas.', flush=True)
                return
        except Exception:
            pass
        iteration += 1
        if iteration % 5 == 0:
            print('Esperando readiness de '+name+'...', flush=True)
        time.sleep(2)
    raise RuntimeError('Readiness no confirmada: '+name)


def main():
    if os.geteuid() != 0 or socket.gethostname().split('.')[0] != 'arqwebserver':
        raise RuntimeError('Ejecutar con sudo en VM-1 arqwebserver')
    folder = Path(__file__).resolve().parent
    subprocess.run(['sha256sum', '--check', '--quiet', 'SHA256SUMS'], cwd=folder, check=True)
    tags = dict(line.split('=', 1) for line in (folder/'trazas-build.env').read_text().splitlines() if line)
    for _, key, _, _ in SERVICES:
        if not re.fullmatch(r'cna-(audit-svc|event-bridge-svc|search-svc):1\.1\.0-[a-f0-9]{7}-[a-f0-9]{12}', tags[key]):
            raise ValueError('Etiqueta inesperada; no desplegar latest ni resolver imágenes remotas')
    if docker('node', 'inspect', 'cna-node1', '--format', '{{.Status.State}}') != 'ready':
        raise RuntimeError('VM-2 no está Ready')
    if not isinstance(read_json('http://127.0.0.1:16686/api/v3/services').get('services', []), list):
        raise RuntimeError('API Jaeger inválida')
    # Un protobuf vacío confirma la ruta sin crear spans ni eventos de prueba.
    request = Request(ENDPOINT, data=b'', headers={'Content-Type': 'application/x-protobuf'})
    with build_opener(ProxyHandler({})).open(request, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError('La entrada OTLP no acepta datos')
    print('Jaeger y entrada privada OTLP disponibles; lote vacío sin spans.', flush=True)
    os.umask(0o077)
    backup = Path(tempfile.mkdtemp(prefix='cna-c3-trazas.', dir='/var/backups'))
    before = {name: json.loads(docker('service', 'inspect', name))[0] for name, *_ in SERVICES}
    (backup/'servicios-antes.json').write_text(json.dumps(before, indent=2)+'\n')
    print('Respaldo privado de especificaciones:', backup, flush=True)
    for name, key, port, label in SERVICES:
        wait_ready(port, label)
        print('Actualizando '+name+' -> '+tags[key], flush=True)
        try:
            subprocess.run(['docker', 'service', 'update', '--no-resolve-image',
                '--image', tags[key], '--env-add', 'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT='+ENDPOINT,
                '--update-order', 'stop-first', '--update-parallelism', '1',
                '--update-failure-action', 'rollback', '--detach=false', name], check=True, timeout=210)
            current = json.loads(docker('service', 'inspect', name))[0]
            if current['Spec']['TaskTemplate']['ContainerSpec']['Image'] != tags[key]:
                raise RuntimeError('El orquestador no conservó la imagen solicitada')
            wait_ready(port, label)
        except BaseException:
            print('Actualización no confirmada; intentando restaurar el servicio actual...', flush=True)
            current = json.loads(docker('service', 'inspect', name))[0]
            old_image = before[name]['Spec']['TaskTemplate']['ContainerSpec']['Image']
            if current['Spec']['TaskTemplate']['ContainerSpec']['Image'] != old_image:
                subprocess.run(['docker', 'service', 'update', '--rollback', '--detach=false', name],
                               check=True, timeout=210)
            wait_ready(port, label, seconds=120)
            print('Servicio actual restaurado. No se declara completada la actualización C3.', flush=True)
            raise
    for name, _, port, label in SERVICES:
        current = json.loads(docker('service', 'inspect', name))[0]
        old = before[name]['Spec']['TaskTemplate']
        new = current['Spec']['TaskTemplate']
        if old.get('Resources') != new.get('Resources'):
            raise RuntimeError('Se alteraron recursos de '+name)
        if old['ContainerSpec'].get('Secrets') != new['ContainerSpec'].get('Secrets'):
            raise RuntimeError('Se alteraron secretos de '+name)
        if old['ContainerSpec'].get('Mounts') != new['ContainerSpec'].get('Mounts'):
            raise RuntimeError('Se alteraron montajes de '+name)
        wait_ready(port, label)
    subprocess.run(['curl', '--cacert', '/etc/ssl/certs/bookstack.crt',
        '--resolve', 'bookstack.local:443:127.0.0.1', '-fsS', '--max-time', '10',
        '-o', '/dev/null', '-w', 'BookStack login: HTTP %{http_code}\n',
        'https://bookstack.local/login'], check=True)
    print('PASS preparación F7-E11: tres imágenes actualizadas, OTLP habilitado y dependencias listas.', flush=True)
    print('Límites, secretos y montajes conservados. No se modificaron páginas ni se publicaron eventos de negocio.', flush=True)
    print('Pendiente: observar una nueva edición real en Jaeger y exportar su traza/captura.', flush=True)


if __name__ == '__main__':
    main()
