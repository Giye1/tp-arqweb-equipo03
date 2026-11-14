"""Agregar procedencia Git y hashes al archivo exportado; sin archivos locales."""
import hashlib
import io
from pathlib import Path
import re
import sys
import tarfile


def main():
    source=Path(sys.argv[1])
    commit=sys.argv[2]
    mode=sys.argv[3] if len(sys.argv)>3 else 'git'
    assert mode in {'git','preparacion'}
    assert re.fullmatch('[0-9a-f]{40}',commit)
    target=source.with_suffix('.tar.gz')
    hashes=[]
    with tarfile.open(source,'r') as original, tarfile.open(target,'w:gz') as output:
        for member in original.getmembers():
            if member.isfile():
                content=original.extractfile(member).read()
                assert member.name.startswith('cna/deploy/')
                hashes.append(hashlib.sha256(content).hexdigest()+'  '+member.name+'\n')
                output.addfile(member,io.BytesIO(content))
            elif member.isdir():
                output.addfile(member)
            else:
                raise ValueError('Tipo de entrada inesperado: '+member.name)
        for name,content in [('SOURCE-COMMIT.txt',(commit+'\n').encode()),
                             ('SOURCE-MODE.txt',(mode+'\n').encode()),
                             ('SOURCE-SHA256SUMS',''.join(hashes).encode())]:
            member=tarfile.TarInfo(name)
            member.mode=0o644
            member.size=len(content)
            output.addfile(member,io.BytesIO(content))
    print('Modo:',mode)
    print('Fuente Git:' if mode=='git' else 'Commit base (incluye cambios locales sin commit):',commit)
    print('Paquete:',target)
    print('SHA-256:',hashlib.sha256(target.read_bytes()).hexdigest())


if __name__=='__main__': main()
