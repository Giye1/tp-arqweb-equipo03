#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == arqwebserver ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
python3 test_logs_agent.py
curl -fsS --max-time 5 http://127.0.0.1:3100/ready
ufw status | grep -q '^Status: active'
nginx -t
python3 - <<'PY'
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlunsplit
import os, pwd, shutil, subprocess, tempfile
source=Path('cna-observabilidad-interna.conf')
target=Path('/etc/nginx/conf.d/cna-observabilidad-interna.conf')
backup=Path(tempfile.mkdtemp(prefix='cna-c3-correlacion.',dir='/var/backups'))
old=target.read_bytes() if target.exists() else None
if old is not None:
    (backup/'cna-observabilidad-interna.conf').write_bytes(old)
private=Path('/home/arqweb/.cna-private')
original=private/'bookstack-webhook-url.txt'
parts=urlsplit(original.read_text().strip())
assert parts.path=='/internal/webhooks/bookstack' and parse_qs(parts.query).get('token')
new=private/'bookstack-webhook-gateway-url.txt'
new.write_text(urlunsplit(('http','127.0.0.1:9085',parts.path,parts.query,''))+'\n')
new.chmod(0o600)
account=pwd.getpwnam('arqweb'); os.chown(new,account.pw_uid,account.pw_gid)
try:
    shutil.copyfile(source,target); target.chmod(0o644)
    subprocess.run(['nginx','-t'],check=True)
    subprocess.run(['systemctl','reload','nginx'],check=True)
except Exception:
    if old is None: target.unlink(missing_ok=True)
    else: target.write_bytes(old)
    subprocess.run(['nginx','-t'],check=True)
    subprocess.run(['systemctl','reload','nginx'],check=True)
    raise
print('Nginx validado y recargado. Respaldo:',backup)
print('URL privada preparada en',new,'; NO se cambió el Webhook en BookStack.')
env=Path('/var/www/bookstack/.env').read_text()
explicit=any(line.strip().startswith('ALLOWED_SSR_HOSTS=') for line in env.splitlines())
print('Allowlist SSR explícita en BookStack:',explicit,'; si bloquea el nuevo destino, revisar alcance sin desactivar protección global.')
PY
ufw allow in on ens37 from 192.168.145.130 to 192.168.145.129 port 9088 proto tcp
bash ./instalar-agente-logs.sh
# Petición SIN token: verifica el paso por Nginx y no crea ningún evento.
python3 - <<'PY'
import json,re
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
request=Request('http://127.0.0.1:9085/internal/webhooks/bookstack',data=b'{}',headers={'Content-Type':'application/json'})
try:
    build_opener(ProxyHandler({})).open(request,timeout=8)
    raise AssertionError('Se esperaba rechazo sin token')
except HTTPError as response:
    body=json.load(response)
    rid=response.headers.get('X-Request-ID','')
    assert response.code==401 and re.fullmatch('[a-f0-9]{32}',rid)
    assert body['error']['request_id']==rid
    print('Entrada interna: HTTP 401 sin token; request_id Nginx/bridge coincidente:',rid)
PY
systemctl start cna-c3-logs.service
curl --cacert /etc/ssl/certs/bookstack.crt --resolve bookstack.local:443:127.0.0.1 \
  -fsS --max-time 10 -o /dev/null -w 'BookStack login: HTTP %{http_code}\n' https://bookstack.local/login
journalctl -u cna-c3-logs.service -n 6 --no-pager -o cat
echo 'PASS preparación F7-E10: ingesta privada de logs y gateway interno listos.'
echo 'Falta instalar agente de VM-2, cambiar el destino del Webhook y verificar una edición real.'
echo 'No copiar la URL privada ni el token al chat o al repositorio.'
