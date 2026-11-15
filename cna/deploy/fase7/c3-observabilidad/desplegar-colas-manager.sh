#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || {
  echo 'Ejecutar con sudo en VM-1 arqwebserver.'; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
[[ $(docker node inspect cna-node1 --format '{{.Status.State}}') == ready ]] || {
  echo 'VM-2 no está Ready.'; exit 1;
}
for secret in cna_nats_token cna_export_redis_password; do docker secret inspect "$secret" >/dev/null; done
hash=$(sha256sum collector.py | cut -c 1-12)
config=cna_c3_collector_$hash
docker config inspect "$config" >/dev/null 2>&1 || docker config create "$config" collector.py >/dev/null
export COLLECTOR_CONFIG="$config"
python3 - <<'PY'
import json, os, pathlib, subprocess
image=subprocess.check_output(['docker','service','inspect','cna_export','--format','{{.Spec.TaskTemplate.ContainerSpec.Image}}'],text=True).strip()
assert image.startswith('cna-export-svc:1.0.0-') and ':latest' not in image
service={'image':image, 'entrypoint':['python','/opt/cna/collector.py'], 'command':[],
 'user':'10001:10001','read_only':True, 'cap_drop':['ALL'],
 'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1'},
 'networks':['backend'],
 'configs':[{'source':'collector','target':'/opt/cna/collector.py','mode':292}],
 'secrets':[{'source':'nats_token','target':'nats_token'}, {'source':'redis_password','target':'redis_password'}],
 'ports':[{'published':8086,'target':8000,'protocol':'tcp','mode':'host'}],
 'healthcheck':{'test':['CMD','python','-c',"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=2)"],
                'interval':'20s','timeout':'4s','start_period':'15s','retries':3},
 'logging':{'driver':'json-file','options':{'max-size':'5m','max-file':'2'}},
 'deploy':{'replicas':1,'placement':{'constraints':['node.hostname == cna-node1']},
           'resources':{'limits':{'cpus':'0.25','memory':'96M'}},
           'restart_policy':{'condition':'any','delay':'5s'}}}
manifest={'version':'3.8','services':{'collector':service},
 'networks':{'backend':{'external':True,'name':'cna_backend'}},
 'configs':{'collector':{'external':True,'name':os.environ['COLLECTOR_CONFIG']}},
 'secrets':{'nats_token':{'external':True,'name':'cna_nats_token'},
            'redis_password':{'external':True,'name':'cna_export_redis_password'}}}
pathlib.Path('collector-stack.generated.json').write_text(json.dumps(manifest,indent=2)+'\n')
PY
docker stack deploy --resolve-image never -c collector-stack.generated.json cna_obs
echo 'Esperando al recolector privado (colas y worker)...'
for attempt in $(seq 1 45); do
  if curl -fsS --connect-timeout 2 --max-time 8 http://192.168.145.130:8086/metrics -o /dev/null && \
     curl -fsS --connect-timeout 2 --max-time 5 http://192.168.145.130:8086/worker-metrics -o /dev/null; then break; fi
  sleep 2
done
curl -fsS --max-time 8 http://192.168.145.130:8086/metrics | grep -E '^cna_(nats|redis)'
curl -fsS --max-time 5 http://192.168.145.130:8086/worker-metrics | grep -E '^http_(requests_total|request_duration_seconds_count)'
export C3_PRIVATE_DIR=/var/lib/cna-observabilidad-private
docker compose config --quiet
docker compose run --rm --no-deps --entrypoint /bin/promtool prometheus check config /etc/prometheus/prometheus.yml
docker compose restart prometheus
echo 'Actualizando tablero provisionado; Grafana lo lee automáticamente.'
echo 'PASS despliegue C3: recolector de solo lectura en red privada, worker y colas reales.'
echo 'Pendiente revisar tablero y F7-E9; logs, traza y alerta aún no acreditados.'
