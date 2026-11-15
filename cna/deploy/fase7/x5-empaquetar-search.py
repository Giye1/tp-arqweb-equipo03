"""Paquete minimo y verificable para preparar la imagen S1 de X5; sin secretos."""
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[3]


def main():
    paths = [ROOT/'cna/services/requirements.lock', ROOT/'cna/services/search-svc/Dockerfile',
             ROOT/'cna/services/tests/test_search.py', ROOT/'cna/services/tests/test_audit.py',
             ROOT/'cna/services/tests/test_search_resilience.py',
             ROOT/'cna/deploy/fase7/x5-preparar-search-worker.sh',
             ROOT/'cna/deploy/fase7/x5-actualizar-search-manager.sh',
             ROOT/'cna/deploy/fase7/x5-resiliencia-search.md']
    for folder in ('search_svc', 'audit_svc', 'tools'):
        paths += sorted((ROOT/'cna/services'/folder).glob('*.py'))
    paths += sorted((ROOT/'cna/contracts').glob('*.yaml'))
    files = {}
    for path in paths:
        assert path.is_file() and not path.is_symlink(), 'Archivo ausente o enlace inesperado.'
        files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    checks = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    source_hash = hashlib.sha256(''.join(name+checks[name] for name in checks).encode()).hexdigest()[:12]
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    image = 'cna-search-svc:1.0.1-'+commit[:7]+'-'+source_hash
    env = ('BUILD_COMMIT='+commit+'\nSEARCH_IMAGE='+image+'\nSOURCE_MODE=working-tree\n').encode()
    files['cna/deploy/fase7/x5-build.env'] = env
    files['SHA256SUMS'] = ''.join(hashlib.sha256(data).hexdigest()+'  '+name+'\n'
                               for name, data in sorted(files.items())).encode()
    target = ROOT/'tmp/f7-x5-search.tar.gz'
    target.parent.mkdir(exist_ok=True)
    with tarfile.open(target, 'w:gz') as archive:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            archive.addfile(info, io.BytesIO(data))
    with tarfile.open(target) as archive:
        for name, digest in checks.items():
            assert hashlib.sha256(archive.extractfile(name).read()).hexdigest() == digest
    print('Paquete:', target)
    print('Imagen:', image)
    print('SHA-256 del paquete:', hashlib.sha256(target.read_bytes()).hexdigest())
    print('Origen: arbol de trabajo; commit base '+commit+'. No se afirma que los cambios esten comprometidos.')
    print('Solo archivos enumerados de codigo, pruebas y contratos. No se desplego ni se aplico latencia.')


if __name__ == '__main__':
    main()
