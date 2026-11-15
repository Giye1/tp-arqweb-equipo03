"""Empaqueta solamente fuentes/configuración de C3, nunca datos de las VM."""
import hashlib
import io
from pathlib import Path
import tarfile


def main():
    folder = Path(__file__).with_name('c3-observabilidad')
    files = sorted(f for f in folder.rglob('*') if f.is_file()
                   and '__pycache__' not in f.parts
                   and (f.suffix in ('.py', '.sh', '.md', '.yaml', '.yml', '.json', '.conf')
                        or f.name == 'trazas-build.env')
                   and '.generated.' not in f.name)
    assert files and all(not f.is_symlink() for f in files)
    sources = {f.relative_to(folder).as_posix(): f for f in files}
    configs = Path(__file__).resolve().parents[2]/'observability'
    for f in sorted(configs.rglob('*')):
        if f.is_file() and f.suffix in ('.json', '.yaml', '.yml', '.conf', '.md'):
            assert not f.is_symlink()
            name = f.relative_to(configs).as_posix()
            if name == 'README.md':
                name = 'OBSERVABILITY.md'
            assert name not in sources
            sources[name] = f
    checks = folder/'SHA256SUMS'
    checks.write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+name+'\n'
                              for name,f in sorted(sources.items())), encoding='ascii')
    target = Path(__file__).resolve().parents[3]/'tmp/c3-observabilidad-logs.tar.gz'
    target.parent.mkdir(exist_ok=True)
    with tarfile.open(target, 'w:gz') as archive:
        for name,f in list(sorted(sources.items())) + [('SHA256SUMS', checks)]:
            raw = f.read_bytes()
            entry = tarfile.TarInfo('c3-observabilidad/'+name)
            entry.size = len(raw)
            entry.mode = 0o755 if f.suffix == '.sh' else 0o644
            archive.addfile(entry, io.BytesIO(raw))
    with tarfile.open(target) as archive:
        for name,f in sources.items():
            assert archive.extractfile('c3-observabilidad/'+name).read() == f.read_bytes()
    print('Paquete:', target)
    print('Archivos:', len(sources)+1, '; SHA-256:', hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
