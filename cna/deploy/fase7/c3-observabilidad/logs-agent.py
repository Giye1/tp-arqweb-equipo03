"""Envío acotado a Loki de JSON ya emitido por Nginx o por tres servicios.

No recibe credenciales ni publica logs crudos. Solo avanza posiciones después
del ACK HTTP de Loki. Las rotaciones y contenedores eliminados antes del sondeo
pueden perder su último tramo: no se promete entrega durable de telemetría.
"""
import calendar
import json
import math
import os
import re
import socket
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

SERVICES = {'cna_bridge': 'event-bridge', 'cna_search': 'search-svc', 'cna_audit': 'audit-svc'}


def timestamp_ns(value):
    match = re.fullmatch(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)', value)
    if not match:
        raise ValueError('Timestamp inválido')
    whole = datetime.fromisoformat(match[1] + match[3].replace('Z', '+00:00'))
    return calendar.timegm(whole.utctimetuple()) * 1_000_000_000 + int((match[2] or '').ljust(9, '0'))


def sanitize(raw, service):
    if not isinstance(raw, dict):
        return None
    if raw.get('service') != service or not isinstance(raw.get('timestamp'), str):
        return None
    try:
        timestamp_ns(raw['timestamp'])
    except ValueError:
        return None
    message = raw.get('message', '')
    request_id = raw.get('request_id', '-')
    result = {'timestamp': raw['timestamp'], 'service': service,
              'level': raw.get('level') if raw.get('level') in ('debug','info','warning','error','critical') else 'info',
              'request_id': request_id if isinstance(request_id, str) and re.fullmatch(r'[A-Za-z0-9._-]{1,128}', request_id) else '-',
              'message': message if isinstance(message, str) and re.fullmatch(r'[a-z][a-z0-9_]{0,63}', message) else 'redacted_unclassified'}
    for key, size in (('trace_id', 32), ('span_id', 16)):
        if isinstance(raw.get(key), str) and re.fullmatch('[a-f0-9]{'+str(size)+'}', raw[key]):
            result[key] = raw[key]
    if type(raw.get('status')) is int and 100 <= raw['status'] <= 599:
        result['status'] = raw['status']
    if type(raw.get('latency')) in (int, float) and math.isfinite(raw['latency']) and 0 <= raw['latency'] <= 3600:
        result['latency'] = raw['latency']
    if raw.get('method') in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'):
        result['method'] = raw['method']
    path = raw.get('path', '')
    if isinstance(path, str) and (path.startswith('/v2/') or path == '/internal/webhooks/bookstack'):
        result['path'] = path.split('?', 1)[0][:256]
    return result


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True, stderr=subprocess.DEVNULL, timeout=10)


def read_containers(state, node):
    end = datetime.fromtimestamp(time.time()-1, timezone.utc).isoformat()
    default = datetime.fromtimestamp(time.time()-15, timezone.utc).isoformat()
    entries = []
    for name, service in SERVICES.items():
        ids = docker('ps', '--filter', 'label=com.docker.swarm.service.name='+name, '-q').split()
        if len(ids) > 6:
            raise ValueError('Demasiadas réplicas para este perfil de recolección')
        for cid in ids:
            since = state.setdefault('containers', {}).get(cid, default)
            raw = docker('logs', '--timestamps', '--since', since, '--until', end, '--tail', '5000', cid)
            lines = raw.splitlines()
            if len(lines) >= 5000:
                raise ValueError('Límite de lote: revisar frecuencia antes de avanzar cursor')
            for line in lines:
                try:
                    stamp, body = line.split(' ', 1)
                    if timestamp_ns(stamp) <= timestamp_ns(since):
                        continue
                    clean = sanitize(json.loads(body), service)
                    if clean:
                        entries.append(({'project': 'cna', 'node': node, 'service': service, 'source': cid},
                                        timestamp_ns(stamp), clean))
                except (ValueError, TypeError, json.JSONDecodeError):
                    continue
            state['containers'][cid] = end
    return entries


def read_gateway(state, node, filename='/var/log/nginx/cna-api.access.log'):
    path = Path(filename)
    if not path.exists():
        raise FileNotFoundError('Falta access log JSON del gateway')
    stat = path.stat()
    previous = state.get('gateway')
    if previous is None:
        # Empezar desde ahora; no importar sin revisión todo el histórico.
        state['gateway'] = {'inode': stat.st_ino, 'offset': stat.st_size}
        return []
    offset = previous['offset'] if previous['inode'] == stat.st_ino and previous['offset'] <= stat.st_size else 0
    entries = []
    with path.open('rb') as stream:
        stream.seek(offset)
        data = stream.read(1024*1024)
    for line in data.splitlines(keepends=True):
        if not line.endswith(b'\n'):
            break
        offset += len(line)
        try:
            clean = sanitize(json.loads(line), 'gateway')
            if clean:
                entries.append(({'project': 'cna', 'node': node, 'service': 'gateway', 'source': 'nginx'},
                                timestamp_ns(clean['timestamp']), clean))
        except (ValueError, TypeError, json.JSONDecodeError):
            continue
    state['gateway'] = {'inode': stat.st_ino, 'offset': offset}
    return entries


def push(entries, url):
    if not entries:
        return
    groups = defaultdict(list)
    for labels, stamp, record in entries:
        groups[tuple(sorted(labels.items()))].append([str(stamp), json.dumps(record, ensure_ascii=False)])
    payload = {'streams': [{'stream': dict(labels), 'values': sorted(values, key=lambda row: int(row[0]))}
                           for labels, values in groups.items()]}
    request = Request(url, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with build_opener(ProxyHandler({})).open(request, timeout=8) as response:
        if response.status != 204:
            raise RuntimeError('No se confirmó el lote de logs')


def main():
    node = socket.gethostname().split('.')[0]
    if node not in ('arqwebserver', 'cna-node1') or os.geteuid() != 0:
        raise RuntimeError('Ejecutar mediante el servicio local en VM-1 o VM-2')
    folder = Path('/var/lib/cna-c3-logs')
    folder.mkdir(mode=0o700, exist_ok=True)
    position = folder/'positions.json'
    state = json.loads(position.read_text()) if position.exists() else {}
    entries = read_gateway(state, node) if node == 'arqwebserver' else read_containers(state, node)
    url = 'http://127.0.0.1:3100/loki/api/v1/push' if node == 'arqwebserver' else 'http://192.168.145.129:9088/loki/api/v1/push'
    push(entries, url)
    temporary = position.with_suffix('.next')
    temporary.write_text(json.dumps(state))
    temporary.chmod(0o600)
    temporary.replace(position)
    print(json.dumps({'service': 'c3-logs-agent', 'node': node, 'message': 'batch_confirmed', 'records': len(entries)}))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'service': 'c3-logs-agent', 'level': 'error', 'message': 'batch_not_confirmed',
                          'error_type': type(exc).__name__}))
        raise SystemExit(1)
