"""Paquete previo sin commit. No acredita la exportacion limpia de Git."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[3]
DEPLOY=ROOT/'cna/deploy'
FILES=[
    'b2-audit/postgres-init.sh','b2-audit/nats.conf','b2-audit/nats-start.sh',
    'b2-export/redis-start.sh','b5-gateway/cna-api.conf',
    'b5-gateway/instalar-gateway-vm1.sh',
]


def main():
    target=ROOT/'tmp/f6-despliegue-preparacion.tar'
    target.parent.mkdir(exist_ok=True)
    files=[DEPLOY/name for name in FILES]
    files+=sorted((DEPLOY/'stack-completo').glob('*.py'))
    files+=sorted((DEPLOY/'stack-completo').glob('*.sh'))
    files+=[DEPLOY/'stack-completo/README.md']
    with tarfile.open(target,'w') as archive:
        for path in files:
            assert path.is_file() and not path.is_symlink()
            archive.add(path,arcname=path.relative_to(ROOT).as_posix(),recursive=False)
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    helper=DEPLOY/'stack-completo/sellar-paquete.py'
    subprocess.run([sys.executable,str(helper),str(target),commit,'preparacion'],check=True)


if __name__=='__main__': main()
