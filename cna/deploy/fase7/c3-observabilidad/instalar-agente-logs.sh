#!/usr/bin/env bash
set -euo pipefail
node=$(hostnamectl --static)
[[ $EUID -eq 0 && ( $node == arqwebserver || $node == cna-node1 ) ]] || exit 1
cd "$(dirname "$(readlink -f "$0")")"
sha256sum --check --quiet SHA256SUMS
install -d -m 755 /usr/local/lib/cna-c3
install -m 644 logs-agent.py /usr/local/lib/cna-c3/logs-agent.py
install -d -m 700 /var/lib/cna-c3-logs
cat > /etc/systemd/system/cna-c3-logs.service <<'UNIT'
[Unit]
Description=Logs JSON filtrados de CNA hacia Loki
After=network-online.target docker.service

[Service]
Type=oneshot
User=root
ExecStart=/usr/bin/python3 /usr/local/lib/cna-c3/logs-agent.py
Environment=DOCKER_CONFIG=/run/cna-c3-docker
RuntimeDirectory=cna-c3-docker
StateDirectory=cna-c3-logs
StateDirectoryMode=0700
MemoryMax=96M
CPUQuota=20%
TimeoutStartSec=45
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
UNIT
cat > /etc/systemd/system/cna-c3-logs.timer <<'UNIT'
[Unit]
Description=Sondeo local de logs CNA cada cinco segundos

[Timer]
OnBootSec=10s
OnUnitInactiveSec=5s
AccuracySec=1s
Unit=cna-c3-logs.service

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now cna-c3-logs.timer
systemctl start cna-c3-logs.service
systemctl is-active cna-c3-logs.timer
journalctl -u cna-c3-logs.service -n 4 --no-pager -o cat
echo 'Agente instalado. Posiciones privadas; salida solo con campos permitidos, sin payloads ni tokens.'
