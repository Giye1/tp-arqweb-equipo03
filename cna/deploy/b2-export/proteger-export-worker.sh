#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || {
  echo 'Ejecutar con sudo solo en VM-2 cna-node1.' >&2; exit 1;
}
filter=/usr/local/sbin/cna-port-filter
[[ -f $filter ]] || { echo 'Falta el filtro de puertos de B4.' >&2; exit 1; }
if ! grep -Fq '# CNA-EXPORT-PORTS-v1' "$filter"; then
  cp -a "$filter" /root/cna-port-filter-antes-s3.sh
  cat >> "$filter" <<'FILTER'

# CNA-EXPORT-PORTS-v1
for port in 8083 9000 9001; do
  allow=(-i ens37 -s 192.168.145.129 -p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport "$port" -j ACCEPT)
  deny=(-p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport "$port" -j DROP)
  iptables -C CNA-PORTS "${allow[@]}" 2>/dev/null || iptables -A CNA-PORTS "${allow[@]}"
  iptables -C CNA-PORTS "${deny[@]}" 2>/dev/null || iptables -A CNA-PORTS "${deny[@]}"
done
FILTER
fi
bash "$filter" --apply
for port in 8083 9000 9001; do
  ufw allow in on ens37 from 192.168.145.129 to 192.168.145.130 port "$port" proto tcp
done
printf '{"node":"cna-node1","source":"192.168.145.129","ports":[8083,9000,9001]}\n' > /var/lib/cna-port-filter/export-ready.json
chmod 644 /var/lib/cna-port-filter/export-ready.json
printf '\nS3: puertos 8083/9000/9001 restringidos a VM-1. Filtro persistente preparado.\n'
iptables -S CNA-PORTS
