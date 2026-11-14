#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 && $(hostnamectl --static) == cna-node1 ]] || exit 1
filter=/usr/local/sbin/cna-port-filter
[[ -f $filter ]] || { echo 'Falta filtro privado de B4.' >&2; exit 1; }
if ! grep -Fq '# CNA-MEDIA-PORT-v1' "$filter"; then
  cp -a "$filter" /root/cna-port-filter-antes-s4.sh
  cat >> "$filter" <<'FILTER'

# CNA-MEDIA-PORT-v1
allow=(-i ens37 -s 192.168.145.129 -p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport 8084 -j ACCEPT)
deny=(-p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport 8084 -j DROP)
iptables -C CNA-PORTS "${allow[@]}" 2>/dev/null || iptables -A CNA-PORTS "${allow[@]}"
iptables -C CNA-PORTS "${deny[@]}" 2>/dev/null || iptables -A CNA-PORTS "${deny[@]}"
FILTER
fi
bash "$filter" --apply
ufw allow in on ens37 from 192.168.145.129 to 192.168.145.130 port 8084 proto tcp
printf '{"node":"cna-node1","source":"192.168.145.129","ports":[8084]}\n' > /var/lib/cna-port-filter/media-ready.json
chmod 644 /var/lib/cna-port-filter/media-ready.json
printf 'Puerto S4 8084 restringido a VM-1; filtro persistente.\n'
