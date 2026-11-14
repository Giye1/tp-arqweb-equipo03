#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")"
python3 - <<'PY'
import subprocess
from importlib.machinery import SourceFileLoader
module=SourceFileLoader('stack','render-stack.py').load_module()
for image in sorted(set(module.IMAGES.values()) | {'cna-minio-client:2025.08.13'}):
    subprocess.run(['docker','image','inspect','--format','{{.Id}}',image],check=True,stdout=subprocess.DEVNULL)
    print('Imagen disponible:',image)
for volume in module.manifest()['volumes'].values():
    name=volume['name']
    subprocess.run(['docker','volume','inspect',name],check=True,stdout=subprocess.DEVNULL)
    print('Volumen existente:',name)
PY
filter=/usr/local/sbin/cna-port-filter
[[ -f $filter ]] || { echo 'Falta el filtro privado de B4.' >&2; exit 1; }
if ! grep -Fq '# CNA-AUDIT-PORT-v1' "$filter"; then
  cp -a "$filter" /root/cna-port-filter-antes-b5.sh
  cat >> "$filter" <<'FILTER'

# CNA-AUDIT-PORT-v1
allow=(-i ens37 -s 192.168.145.129 -p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport 8082 -j ACCEPT)
deny=(-p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport 8082 -j DROP)
iptables -C CNA-PORTS "${allow[@]}" 2>/dev/null || iptables -A CNA-PORTS "${allow[@]}"
iptables -C CNA-PORTS "${deny[@]}" 2>/dev/null || iptables -A CNA-PORTS "${deny[@]}"
FILTER
fi
bash "$filter" --apply
ufw allow in on ens37 from 192.168.145.129 to 192.168.145.130 port 8082 proto tcp
for port in 8081 8082 8083 8084 8085 9000 9001; do
  iptables -C CNA-PORTS -i ens37 -s 192.168.145.129 -p tcp -m conntrack \
    --ctdir ORIGINAL --ctorigdstport "$port" -j ACCEPT
  iptables -C CNA-PORTS -p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport "$port" -j DROP
done
printf '{"node":"cna-node1","source":"192.168.145.129","ports":[8081,8082,8083,8084,8085,9000,9001]}\n' \
  > /var/lib/cna-port-filter/stack-ready.json
chmod 644 /var/lib/cna-port-filter/stack-ready.json
echo 'PASS: imagenes y volumenes disponibles; filtro de auditoria preparado y puertos privados verificados.'
echo 'No se publico ningun puerto nuevo ni se modificaron datos de los volumenes.'
