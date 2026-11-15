#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo en VM-2 cna-node1.'; exit 1;
}
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
image=cna-export-svc:1.0.0-a151dc4-e9c7ee889430
docker image inspect "$image" >/dev/null
docker run --rm --network none --read-only --user 10001:10001 --no-healthcheck \
  --cap-drop ALL --security-opt no-new-privileges --memory 96m --cpus .25 \
  --mount "type=bind,src=$PWD,dst=/opt/cna,readonly" \
  --entrypoint python "$image" /opt/cna/test_collector.py
filter=/usr/local/sbin/cna-port-filter
[[ -f $filter ]] || { echo 'Falta filtro privado existente; no publicar el recolector.'; exit 1; }
if ! grep -Fq '# CNA-C3-PORT-v1' "$filter"; then
  cp -a "$filter" /root/cna-port-filter-antes-c3.sh
  cat >> "$filter" <<'RULES'

# CNA-C3-PORT-v1
allow=(-i ens37 -s 192.168.145.129 -p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport 8086 -j ACCEPT)
deny=(-p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport 8086 -j DROP)
iptables -C CNA-PORTS "${allow[@]}" 2>/dev/null || iptables -A CNA-PORTS "${allow[@]}"
iptables -C CNA-PORTS "${deny[@]}" 2>/dev/null || iptables -A CNA-PORTS "${deny[@]}"
RULES
fi
bash "$filter" --apply
ufw allow in on ens37 from 192.168.145.129 to 192.168.145.130 port 8086 proto tcp
echo 'PASS preparación C3: tres pruebas, imagen existente y puerto 8086 limitado a VM-1.'
echo 'No se consumieron mensajes ni se publicó todavía el recolector.'
