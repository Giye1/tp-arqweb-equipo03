"""F7-E8: htop visible y docker stats/proc registrados, sin argumentos de procesos."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time

HTOPRC = '''fields=0 48 46 47 39 49 123
sort_key=46
sort_direction=-1
hide_kernel_threads=1
hide_userland_threads=1
show_program_path=0
header_margin=1
left_meters=Hostname AllCPUs Memory Swap
left_meter_modes=2 1 1 1
right_meters=Tasks LoadAverage Uptime Clock
right_meter_modes=2 2 2 2
delay=10
'''


def main():
    import pwd
    node = socket.gethostname().split('.')[0]
    assert os.geteuid() == 0 and node in ('arqwebserver', 'cna-node1'), 'Ejecutar con sudo python3 en VM-1 o VM-2.'
    assert shutil.which('htop') and shutil.which('docker')
    assert os.isatty(0) and os.isatty(1), 'Ejecutar en una terminal SSH interactiva, sin pipe ni tee.'
    account = pwd.getpwnam(os.environ.get('SUDO_USER', 'arqweb'))
    folder = Path(account.pw_dir)/'F7-C2-recursos'
    folder.mkdir(mode=0o755, exist_ok=True)
    os.chown(folder, account.pw_uid, account.pw_gid)
    run = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target = folder/('F7-E8-'+node+'-'+run+'.jsonl')
    stop = threading.Event()
    errors = []

    def sample():
        previous = None
        with target.open('w', encoding='utf-8', buffering=1) as out:
            os.chmod(target, 0o644)
            while not stop.is_set():
                started = datetime.now(timezone.utc).isoformat()
                try:
                    # guest/guest_nice ya estan incluidos en user/nice: no sumarlos otra vez.
                    cpu = [int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
                    total, idle = sum(cpu), cpu[3]+cpu[4]
                    used = None
                    if previous and total > previous[0]:
                        used = 100*(1-(idle-previous[1])/(total-previous[0]))
                    previous = total, idle
                    memory = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
                              if line.startswith(('MemTotal:', 'MemAvailable:'))}
                    result = subprocess.run(['docker', 'stats', '--no-stream', '--format', '{{json .}}'],
                                            text=True, capture_output=True, timeout=8)
                    rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
                    out.write(json.dumps(dict(started_at=started, ended_at=datetime.now(timezone.utc).isoformat(),
                        node=node, host_cpu_percent=used, host_memory_total_MiB=memory['MemTotal']/1024,
                        host_memory_available_MiB=memory['MemAvailable']/1024, docker_exit=result.returncode,
                        containers=rows, no_containers=not rows), ensure_ascii=False)+'\n')
                    if result.returncode: errors.append('docker stats devolvio '+str(result.returncode))
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    out.write(json.dumps(dict(started_at=started, node=node, error_type=type(exc).__name__))+'\n')
                stop.wait(1)

    worker = threading.Thread(target=sample)
    worker.start()
    try:
        with tempfile.TemporaryDirectory(prefix='cna-c2-htop-', dir='/run') as temp:
            config = Path(temp)/'htoprc'
            config.write_text(HTOPRC)
            # PROC_COMM muestra el nombre del proceso, no las cabeceras privadas de ab.
            subprocess.run(['htop', '-d', '10'], env=dict(os.environ, HTOPRC=str(config)), check=True)
    finally:
        stop.set()
        worker.join(timeout=12)
        print('Nodo:', node)
        print('Registro F7-E8:', target)
        print('Periodo final UTC:', datetime.now(timezone.utc).isoformat())
        print('Las capturas de htop deben tomarse DURANTE la carga. q cierra esta vista y su recolector.')
        if node == 'arqwebserver':
            print('VM-1 usa servicios nativos; Docker puede no tener contenedores porque el manager esta Drain.')
        if errors: print('Revisar errores del registro:', sorted(set(errors)))


if __name__ == '__main__': main()
