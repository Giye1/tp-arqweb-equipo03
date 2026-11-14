"""Observador efimero: solo GET a la API local Docker, sin imprimir secretos."""
import http.client
import json
import os
import socket
import ssl
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

EXPECTED={'cna_'+name for name in ['search','audit','bridge','export','export_worker',
                                 'media','postgres','nats','export_redis','minio']}


class Docker(http.client.HTTPConnection):
    def __init__(self):
        super().__init__('localhost', timeout=5)

    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect('/var/run/docker.sock')


def get(path):
    connection=Docker()
    try:
        connection.request('GET','/v1.45'+path)
        response=connection.getresponse()
        if response.status!=200:
            raise RuntimeError('API Docker HTTP '+str(response.status))
        return json.loads(response.read())
    finally:
        connection.close()


def main():
    marker=json.loads(Path('/filter/stack-ready.json').read_text())
    assert marker==dict(node='cna-node1',source='192.168.145.129',ports=[8081,8082,8083,8084,8085,9000,9001])
    deadline=time.monotonic()+240
    while time.monotonic()<deadline:
        ready={}
        memory=0
        containers=get('/containers/json')
        for summary in containers:
            name=summary.get('Labels',{}).get('com.docker.swarm.service.name')
            if name not in EXPECTED:
                continue
            item=get('/containers/'+summary['Id']+'/json')
            state=(item.get('State',{}).get('Health') or {}).get('Status','sin-healthcheck')
            if state!='healthy':
                continue
            host=item['HostConfig']
            if not host.get('Memory') or not (host.get('NanoCpus') or host.get('CpuQuota',0)>0):
                continue
            ready[name]={'service':name,'image':item['Config']['Image'],'health':'healthy',
                         'user':item['Config'].get('User',''),
                         'memory_MiB':host['Memory']/1048576}
            memory+=host['Memory']
        if ready.keys()==EXPECTED:
            visible=int(next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines()
                             if line.startswith('MemTotal:')))*1024
            assert memory<visible
            print(datetime.now(timezone.utc).isoformat(),flush=True)
            for name in sorted(ready): print(json.dumps(ready[name]),flush=True)
            print('Diez contenedores healthy. Limites MiB:',memory/1048576,flush=True)
            print('PASS runtime F6-E16: los diez contenedores tienen healthcheck saludable y limites.',flush=True)
            if os.environ.get('VERIFY_AUDIT')=='1':
                key=Path('/run/secrets/audit_api_key').read_text().strip()
                context=ssl.create_default_context(cafile='/run/configs/bookstack-ca.crt')
                context.minimum_version=context.maximum_version=ssl.TLSVersion.TLSv1_3
                request=urllib.request.Request('https://api.bookstack.local/v2/audit?entity=page&id=3&limit=100',
                    headers={'X-API-Key':key,'X-Request-ID':'F6-E16-auditoria-real'})
                with urllib.request.urlopen(request,context=context,timeout=15) as response:
                    assert response.status==200
                    result=json.loads(response.read())
                    rid=response.headers.get('X-Request-ID')
                record=next((row for row in result['items']
                             if row['event_id']=='d8521090-bb3d-4d65-a4b7-728fec445414'),None)
                assert record, 'Falta el registro de auditoria correspondiente al evento real de F6-E4.'
                print('Auditoria real por gateway HTTP 200:',json.dumps(record,ensure_ascii=False),flush=True)
                print('X-Request-ID de consulta gateway:',rid,flush=True)
                print('PASS integracion S2: el evento real de BookStack de F6-E4 esta registrado y consultable por gateway.',flush=True)
            return
        print('Esperando healthy:',', '.join(sorted(EXPECTED-ready.keys())),flush=True)
        time.sleep(3)
    raise RuntimeError('No todos los contenedores quedaron healthy dentro de 240 segundos.')


if __name__=='__main__': main()
