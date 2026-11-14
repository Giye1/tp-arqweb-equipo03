#!/usr/bin/env bash
set -euo pipefail
set +x
[[ $EUID -eq 0 ]] || { echo 'Ejecutar con sudo.' >&2; exit 1; }
node=$(hostnamectl --static)
echo "Nodo: $node"
date -Is
if [[ $node == arqwebserver ]]; then
  echo 'B4: ss -tnp durante peticiones reales a S1 en VM-2. Ventana: 60 s.'
  echo 'Listeners TCP de MariaDB:'
  ss -ltnp '( sport = :3306 )'
  echo 'INICIAR AHORA el mismo script en VM-2. Se conservan todas las muestras.'
  found=0
  for ((i=1;i<=60;i++)); do
    date -Is
    sample=$(ss -Htnp '( sport = :3306 or dport = :3306 )')
    if [[ -n $sample ]]; then
      printf '%s\n' "$sample"
      found=1
    else
      echo 'Sin conexiones TCP a/desde 3306 en esta muestra.'
    fi
    sleep 1
  done
  if [[ $found == 0 ]]; then
    echo 'RESULTADO: no se observaron conexiones TCP con MariaDB en las 60 muestras.'
  else
    echo 'REVISAR: hubo conexiones TCP con MariaDB; identificar origen/proceso antes de concluir.'
  fi
  echo 'La conclusion se limita a la ventana observada; cotejar con la salida simultanea de VM-2.'
elif [[ $node == cna-node1 ]]; then
  id=$(docker ps --filter label=com.docker.swarm.service.name=cna_search -q)
  [[ -n $id && $id != *$'\n'* ]] || { echo 'Falta una tarea S1 activa.' >&2; exit 1; }
  docker exec -i "$id" python -u - <<'PY'
import time, urllib.request
from datetime import datetime, timezone
from search_svc.config import Settings
settings = Settings()
print(datetime.now(timezone.utc).isoformat())
print('B4: 40 consultas reales de busqueda a S1; sin modificar contenido.')
for i in range(40):
    request = urllib.request.Request('http://127.0.0.1:8000/v2/search?q=beta&entity_type=page',
        headers={'X-API-Key': settings.api_key, 'X-Request-ID': 'B4-mariadb-observacion-'+str(i)})
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
        response.read()
    print('Consulta', i+1, 'HTTP 200', flush=True)
    time.sleep(0.5)
print(datetime.now(timezone.utc).isoformat())
print('PASS: 40 peticiones completadas. Correlacionar esta ventana con ss en VM-1.')
PY
else
  echo 'Nodo inesperado; ejecutar solo en VM-1 o VM-2.' >&2
  exit 1
fi
