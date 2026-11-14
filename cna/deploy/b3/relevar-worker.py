"""F6-E9/E10: inspeccion de imagenes/limites; solo lectura, sin secretos."""
import json
import os
import re
import socket
import subprocess
from datetime import datetime,timezone

OWN={'cna_search','cna_audit','cna_export','cna_export_worker','cna_media','cna_bridge'}


def run(*args):
    return subprocess.check_output(args,text=True,timeout=30).strip()


def container_fields(info):
    # Parsear el JSON de Docker evita que una plantilla falle si falta una
    # clave opcional. Conservar solo esta lista blanca; nunca imprimir Env,
    # argumentos de proceso, logs de sondas o contenido de secretos.
    config=info.get('Config') or {}
    host=info.get('HostConfig') or {}
    state=info.get('State') or {}
    return dict(service=(config.get('Labels') or {}).get('com.docker.swarm.service.name'),
        image=config.get('Image',''),image_id=info.get('Image',''),user=config.get('User',''),
        memory=host.get('Memory',0) or 0,nano_cpus=host.get('NanoCpus',0) or 0,
        cpu_quota=host.get('CpuQuota',0) or 0,cpu_period=host.get('CpuPeriod',0) or 0,
        read_only=bool(host.get('ReadonlyRootfs',False)),healthcheck=config.get('Healthcheck'),
        health_state=(state.get('Health') or {}).get('Status','sin-healthcheck'),
        mounts=[dict(type=m.get('Type'),target=m.get('Destination'),rw=m.get('RW'))
                for m in info.get('Mounts',[])])


def main():
    if os.geteuid()!=0 or socket.gethostname().split('.')[0]!='cna-node1':
        raise SystemExit('Ejecutar con sudo python3 solo en VM-2 cna-node1')
    print('Nodo:',socket.gethostname(),flush=True)
    print(datetime.now(timezone.utc).isoformat(),flush=True)
    print('B3 / F6-E9-E10: imagenes, usuario, limites, healthcheck y montajes; no se imprimen variables ni secretos.',flush=True)
    ids=run('docker','ps','--filter','label=com.docker.swarm.service.name','-q').split()
    rows=[container_fields(json.loads(run('docker','inspect',cid))[0]) for cid in ids]
    rows.sort(key=lambda row:row['service'])
    assert OWN<={row['service'] for row in rows},'Falta un proceso de aplicacion'
    images={}
    for row in rows:
        if row['image_id'] not in images:
            info=json.loads(run('docker','image','inspect',row['image_id']))[0]
            images[row['image_id']]={'image':row['image'],'size_MiB':round(info['Size']/1048576,2),
                                     'labels':(info.get('Config') or {}).get('Labels') or {}}
    print('\nF6-E9: docker image ls',flush=True)
    print(run('docker','image','ls','--format','table {{.Repository}}\t{{.Tag}}\t{{.Size}}'),flush=True)
    print('\nImagenes de contenedores activos | tamano MiB',flush=True)
    for image in sorted(images.values(),key=lambda image:image['image']):
        print(image['image'],'|',image['size_MiB'],flush=True)
    print('\nF6-E10: campos filtrados de docker inspect por contenedor',flush=True)
    pending=[]
    for row in rows:
        cpu=row['nano_cpus']/1e9 if row['nano_cpus'] else (row['cpu_quota']/row['cpu_period']
            if row['cpu_quota']>0 and row['cpu_period']>0 else 0)
        row['cpu_limit']=cpu
        row['memory_MiB']=row['memory']/1048576
        assert row['memory']>0 and cpu>0,'Faltan limites en '+row['service']
        assert not row['image'].endswith(':latest'),'Etiqueta latest en '+row['service']
        if row['service'] in OWN:
            assert row['user'] and row['user'].split(':')[0] not in ('root','0'),'USER de aplicacion invalido'
            assert row['read_only'],'Raiz escribible en '+row['service']
            assert row['healthcheck'] and row['healthcheck'].get('Test'),'Sin healthcheck de aplicacion'
            assert row['health_state']=='healthy','Aplicacion no healthy: '+row['service']
            assert re.search(r':\d+\.\d+\.\d+-[0-9a-f]{7,40}-[0-9a-f]+$',row['image']),'Etiqueta de aplicacion invalida'
            labels=images[row['image_id']]['labels']
            assert labels.get('org.opencontainers.image.version')=='1.0.0'
            assert re.fullmatch('[0-9a-f]{7,40}',labels.get('org.opencontainers.image.revision',''))
        elif not row['healthcheck']:
            pending.append(row['service']+': no declara healthcheck individual')
        print(json.dumps(row,ensure_ascii=False,indent=2),flush=True)
    total=sum(row['memory'] for row in rows)
    mem_kib=int(next(line.split()[1] for line in open('/proc/meminfo') if line.startswith('MemTotal:')))
    visible=mem_kib*1024
    assert total<visible,'Los limites superan la RAM visible del nodo'
    print('Presupuesto de contenedores activos MiB:',round(total/1048576,2),flush=True)
    print('RAM visible MiB:',round(visible/1048576,2),flush=True)
    print('Margen teorico para SO/Docker MiB:',round((visible-total)/1048576,2),flush=True)
    print('No es una medicion bajo carga ni incluye replicas/observabilidad futuras.',flush=True)
    print('PASS perfiles de imagen/aplicacion y presupuesto de RAM. Cotejar con Dockerfiles multi-stage del repositorio.',flush=True)
    for item in pending: print('REVISAR plataforma:',item,flush=True)
    print('No se declara Fase 6 completa; unir estas salidas a la revision de B3 y pendientes B4/B5.',flush=True)


if __name__=='__main__': main()
