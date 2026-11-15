"""Perfil temporal X5 en VM-1; restauracion original en finally y a los 10 min."""
from datetime import datetime, timezone
import json
import os
import signal
import socket
import subprocess
import threading
import time
from urllib.request import urlopen

IMAGE = 'cna-search-svc:1.0.1-1544840-379b3b71c79e'


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def docker(*args, timeout=180):
    r = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('Docker '+ ' '.join(args[:3])+': '+r.stderr[-1000:])
    return r.stdout.strip()


def wait_ready():
    deadline = time.monotonic()+150
    while time.monotonic() < deadline:
        try:
            with urlopen('http://192.168.145.130:8081/readyz', timeout=4) as r:
                if r.status == 200 and json.loads(r.read()).get('status') == 'ready':
                    return
        except (OSError, ValueError):
            pass
        time.sleep(3)
    raise RuntimeError('S1 no confirma readyz 200 en el plazo; conservar salida.')


def main():
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'arqwebserver', 'Ejecutar solo con sudo python3 en VM-1.'
    import fcntl
    profile_lock = open('/run/cna-x5-profile.lock', 'a')
    try:
        fcntl.flock(profile_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError('Ya hay un perfil X5 activo en VM-1; usar su terminal para restaurar.') from None
    spec = json.loads(docker('service', 'inspect', 'cna_search'))[0]['Spec']
    assert spec['TaskTemplate']['ContainerSpec']['Image'] == IMAGE, 'Primero actualizar S1 a la imagen X5.'
    assert spec['Mode']['Replicated']['Replicas'] == 1
    env = dict(item.split('=', 1) for item in spec['TaskTemplate']['ContainerSpec'].get('Env', []) if '=' in item)
    assert not (env.get('BOOKSTACK_TIMEOUT') == '1' and env.get('RECONCILE_SECONDS') == '3600'), 'Perfil X5 ya presente: revisar su restauracion antes de repetir.'
    names = ('BOOKSTACK_TIMEOUT', 'RECONCILE_SECONDS')
    original = {name: env.get(name) for name in names}
    lock = threading.Lock()
    state = {'changed': False, 'restore_error': None}

    def restore():
        with lock:
            if not state['changed']:
                return
            args = []
            for name, value in original.items():
                args += ['--env-rm', name] if value is None else ['--env-add', name+'='+value]
            try:
                say('Restaurando las dos variables originales de S1...')
                docker('service', 'update', *args, '--detach=false', 'cna_search')
                state['changed'] = False
                state['restore_error'] = None
                say('Variables originales restauradas; imagen X5 conservada.')
            except Exception as error:
                state['restore_error'] = str(error)
                say('ERROR de restauracion:', state['restore_error'])

    def interrupt(signum, frame):
        raise KeyboardInterrupt('Interrumpido: se intentara restaurar el perfil.')

    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    timer = threading.Timer(600, restore)
    timer.daemon = True
    try:
        wait_ready()
        state['changed'] = True
        timer.start()
        docker('service', 'update', '--env-add', 'BOOKSTACK_TIMEOUT=1',
               '--env-add', 'RECONCILE_SECONDS=3600', '--detach=false', 'cna_search')
        wait_ready()
        say('PERFIL X5 LISTO: timeout 1 s; reconciliacion 3600 s solo para aislar el ensayo.')
        say('AHORA ejecutar x5-latencia-worker.py en VM-2. Mantener esta terminal abierta.')
        while True:
            answer = input('Cuando el ensayo de VM-2 termine (PASS o error y limpieza), escribir RESTAURAR aqui y presionar Enter: ')
            if answer.strip().upper() == 'RESTAURAR':
                break
            say('Perfil sigue activo. Ejecutar el ensayo en VM-2; un Enter vacio no restaura los parametros.')
    finally:
        timer.cancel()
        restore()
    assert not state['changed'], 'No se pudo restaurar: '+str(state['restore_error'])
    wait_ready()
    say('CIERRE PERFIL X5: parametros originales restaurados y S1 /readyz HTTP 200.')


if __name__ == '__main__':
    main()
