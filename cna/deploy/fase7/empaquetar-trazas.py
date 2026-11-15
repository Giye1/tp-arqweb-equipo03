"""Fuente enumerada de las tres imágenes con OpenTelemetry; no contiene secretos."""
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile


def main():
    root = Path(__file__).resolve().parents[3]
    paths = [root/'cna/services/requirements.lock',
             root/'cna/deploy/fase7/c3-observabilidad/preparar-trazas-worker.sh']
    for folder in ('audit-svc','event-bridge','search-svc'):
        paths.append(root/'cna/services'/folder/'Dockerfile')
    for module in ('audit_svc','event_bridge','search_svc','tools'):
        paths += sorted((root/'cna/services'/module).glob('*.py'))
    for name in ('test_audit.py','test_bridge.py','test_search.py','test_search_resilience.py','test_telemetry.py'):
        paths.append(root/'cna/services/tests'/name)
    paths += sorted((root/'cna/contracts').glob('*.yaml'))
    assert all(f.is_file() and not f.is_symlink() for f in paths)
    data = {f.relative_to(root).as_posix(): f.read_bytes() for f in paths}
    digest = hashlib.sha256(''.join(name+hashlib.sha256(data[name]).hexdigest() for name in sorted(data)).encode()).hexdigest()[:12]
    commit = subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
    tags = {key:'cna-'+name+':1.1.0-'+commit[:7]+'-'+digest for key,name in (
        ('AUDIT_IMAGE','audit-svc'),('BRIDGE_IMAGE','event-bridge-svc'),('SEARCH_IMAGE','search-svc'))}
    env = 'BUILD_COMMIT='+commit+'\nSOURCE_MODE=working-tree\n'+''.join(k+'='+v+'\n' for k,v in tags.items())
    data['cna/deploy/fase7/c3-observabilidad/trazas-build.env'] = env.encode()
    data['SHA256SUMS'] = ''.join(hashlib.sha256(raw).hexdigest()+'  '+name+'\n'
                              for name,raw in sorted(data.items())).encode()
    target = root/'tmp/c3-trazas-servicios.tar.gz'
    target.parent.mkdir(exist_ok=True)
    with tarfile.open(target,'w:gz') as archive:
        for name,raw in sorted(data.items()):
            info=tarfile.TarInfo(name);info.size=len(raw);info.mode=0o755 if name.endswith('.sh') else 0o644
            archive.addfile(info,io.BytesIO(raw))
    with tarfile.open(target) as archive:
        for name,raw in data.items():
            assert archive.extractfile(name).read()==raw
    # Copia pública de etiquetas para el futuro despliegue; no configura credenciales.
    (root/'cna/deploy/fase7/c3-observabilidad/trazas-build.env').write_text(env,encoding='utf-8',newline='\n')
    print('Paquete:',target)
    print('Código: árbol de trabajo; commit base:',commit,'; hash de fuentes:',digest)
    for key,value in tags.items(): print(key+'='+value)
    print('SHA-256 paquete:',hashlib.sha256(target.read_bytes()).hexdigest())


if __name__=='__main__':
    main()
