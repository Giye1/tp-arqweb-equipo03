"""Revision comun B2, solo lecturas; ejecutar con sudo python3 en VM-2."""
import json
import os
import socket
import subprocess
import sys
from datetime import datetime,timezone

SERVICES={'cna_search':'search-svc','cna_audit':'audit-svc','cna_export':'export-svc',
          'cna_export_worker':'export-worker','cna_media':'media-svc'}

PROBE=r'''
import ast,json,os,re,time,urllib.request
from pathlib import Path
from uuid import uuid4
service=sys.argv[1]
rid='B2-common-'+uuid4().hex
key=Path(os.environ['SERVICE_API_KEY_FILE']).read_text().strip()
def get(path,auth=False):
    headers={'X-Request-ID':rid}
    if auth: headers['X-API-Key']=key
    request=urllib.request.Request('http://127.0.0.1:8000'+path,headers=headers)
    with urllib.request.urlopen(request,timeout=25) as response:
        assert response.status==200
        assert response.headers.get('X-Request-ID')==rid,'X-Request-ID no conservado'
        return response.read()
health=json.loads(get('/healthz'))
for attempt in range(20):
    try: ready=json.loads(get('/readyz')); break
    except Exception:
        if attempt==19: raise
        time.sleep(1)
assert health['status']=='ok' and ready['status']=='ready'
metrics=get('/metrics').decode()
assert re.search(r'http_requests_total\{[^}]*code="200"',metrics)
assert 'http_request_duration_seconds_bucket' in metrics
assert 'http_request_duration_seconds_count' in metrics
tests=0
for file in Path('/app/tests').glob('test*.py'):
    tree=ast.parse(file.read_text())
    tests+=sum(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name.startswith('test_') for n in ast.walk(tree))
assert tests>=3,'Faltan pruebas en la imagen'
data={}
if service=='cna_search':
    result=json.loads(get('/v2/search?q=beta&entity_type=page&limit=100',True))
    assert any(int(row['entity_id'])==3 for row in result['items'])
    data={'pagina_3_en_busqueda_beta':True}
elif service=='cna_audit':
    result=json.loads(get('/v2/audit?entity=page&id=1320391391&limit=100',True))
    assert any(row['event_id']=='38213507-ee9d-4c9b-8ed8-e901cd1b62e6' for row in result['items'])
    data={'evento_original_F6_E5_conservado':True}
elif service=='cna_export':
    result=json.loads(get('/v2/exports/1b369be4-da20-4155-b958-a48809b97b3e',True))
    assert result['state']=='done' and result['file']['size_bytes']==701828
    data={'job_F6_E6_conservado':'done','bytes':701828}
elif service=='cna_export_worker':
    from export_svc.config import Settings
    from export_svc.store import Store
    from export_svc.storage import Storage
    settings=Settings(); job=Store(settings).get('1b369be4-da20-4155-b958-a48809b97b3e')
    assert job and job['state']=='done'
    head=Storage(settings).client.head_object(Bucket=settings.s3_bucket,Key=job['file']['object_key'])
    assert head['ContentLength']==701828
    assert head['Metadata']['request-id']==job['request_id']
    data={'estado_Redis_y_objeto_MinIO_conservados':True,'bytes':head['ContentLength']}
elif service=='cna_media':
    from PIL import Image
    from io import BytesIO
    ident='823c50fe-9c9e-5ecd-996c-7f1a4f92ff22'
    result=json.loads(get('/v2/media/'+ident,True))
    assert result['size_bytes']==1946
    assert len(get('/v2/media/'+ident+'/content',True))==1946
    thumb=Image.open(BytesIO(get('/v2/media/'+ident+'/thumbnail',True)))
    assert thumb.size==(320,240)
    data={'media_F6_E8_conservado':ident,'miniatura':[320,240]}
print(json.dumps({'service':service,'healthz':200,'readyz':200,'metricas_por_codigo':True,
    'histograma':True,'request_id':rid,'tests_en_imagen':tests,
    'variables_archivos':sorted(k for k in os.environ if k.endswith('_FILE')),'datos':data}))
'''


def run(args,**kwargs):
    return subprocess.run(args,text=True,capture_output=True,check=True,timeout=kwargs.pop('timeout',90),**kwargs)


def main():
    if os.geteuid()!=0 or socket.gethostname().split('.')[0]!='cna-node1':
        raise RuntimeError('Ejecutar con sudo python3 solo en VM-2 cna-node1')
    print('Nodo:',socket.gethostname(),flush=True)
    print(datetime.now(timezone.utc).isoformat(),flush=True)
    print('B2: sondas, metricas, correlacion/logs y datos externos; no se crean eventos ni recursos.',flush=True)
    media_image=None
    for service,log_service in SERVICES.items():
        ids=run(['docker','ps','--filter','label=com.docker.swarm.service.name='+service,'-q']).stdout.split()
        if len(ids)!=1: raise RuntimeError('Se necesita un contenedor activo de '+service)
        cid=ids[0]
        result=run(['docker','exec','-i',cid,'python','-u','-',service],input='import sys\n'+PROBE,timeout=180)
        data=json.loads(result.stdout.strip().splitlines()[-1])
        logs=run(['docker','logs','--since','3m',cid])
        matching=[]
        for line in (logs.stdout+'\n'+logs.stderr).splitlines():
            try: entry=json.loads(line)
            except ValueError: continue
            if entry.get('request_id')==data['request_id']:
                assert {'timestamp','level','service','request_id','message'}<=entry.keys()
                assert entry['service']==log_service
                datetime.fromisoformat(entry['timestamp'].replace('Z','+00:00'))
                matching.append(entry)
        assert matching,'No se encontro log JSON correlacionado de '+service
        data['log_json']=matching[-1]
        data['image']=run(['docker','inspect','--format','{{.Config.Image}}',cid]).stdout.strip()
        if service=='cna_media': media_image=data['image']
        print(json.dumps(data,ensure_ascii=False,indent=2),flush=True)
        print('PASS requisitos comunes y datos:',service,flush=True)
    # Falta conservar la salida Linux de tests S4 en el registro aportado.
    # Ejecutarlos una vez en un contenedor aislado sin red ni datos montados.
    test=run(['docker','run','--rm','--network','none','--read-only','--tmpfs','/tmp',
        '--memory','256M','--cpus','0.5',media_image,'python','-m','unittest','discover','-s','tests','-v'],timeout=180)
    print('Pruebas Linux S4 en contenedor aislado:',flush=True)
    for line in (test.stdout+'\n'+test.stderr).splitlines():
        if line.startswith('Ran ') or line.strip()=='OK': print(line,flush=True)
    print(datetime.now(timezone.utc).isoformat(),flush=True)
    print('PASS revision comun B2: cinco procesos S1/S2/S3 API+worker/S4, sondas, metricas, logs, request_id y datos conservados.',flush=True)
    print('Unir este resultado a la recreacion de VM-1 y a F6-E4--E8; B3/B4/B5 y Fase 7 siguen pendientes.',flush=True)


if __name__=='__main__':
    try: main()
    except subprocess.CalledProcessError as exc:
        # Los comandos de este script nunca contienen credenciales; los valores
        # se leen exclusivamente dentro del contenedor sin imprimirlos.
        print(exc.stdout or '',file=sys.stderr)
        print(exc.stderr or '',file=sys.stderr)
        raise SystemExit('FAIL revision B2: comando interno no completado; no declarar cierre.')
