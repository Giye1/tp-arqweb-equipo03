"""F7-E10: observar una edición manual real mediante logs agregados en Loki."""
import json
import re
import socket
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

EXPECTED = {'gateway': 'http_request', 'event-bridge': 'event_published',
            'search-svc': 'event_applied', 'audit-svc': 'event_recorded'}


def select(records, request_id):
    found = {}
    for stamp, record in sorted(records, key=lambda row: row[0]):
        service = record.get('service')
        if (record.get('request_id') == request_id and service in EXPECTED
                and record.get('message') == EXPECTED[service]):
            if service == 'gateway' and not (record.get('status') == 202
                    and record.get('method') == 'POST'
                    and record.get('path') == '/internal/webhooks/bookstack'):
                continue
            found.setdefault(service, (stamp, record))
    return found


def query(expression, start):
    params = urlencode({'query': expression, 'start': start, 'end': time.time_ns(),
                        'limit': 1000, 'direction': 'backward'})
    with build_opener(ProxyHandler({})).open(
            'http://127.0.0.1:3100/loki/api/v1/query_range?'+params, timeout=8) as response:
        result = json.load(response)
    if result.get('status') != 'success':
        raise RuntimeError('Consulta Loki no confirmada')
    records = []
    for stream in result['data']['result']:
        for stamp, line in stream['values']:
            record = json.loads(line)
            if record.get('service') != stream['stream'].get('service'):
                raise ValueError('Etiqueta de servicio no coincide con JSON')
            records.append((int(stamp), record))
    return records


def main():
    if socket.gethostname().split('.')[0] != 'arqwebserver':
        raise RuntimeError('Ejecutar en VM-1 arqwebserver')
    start = time.time_ns()
    print(datetime.now(timezone.utc).isoformat(), flush=True)
    print('F7-E10: observador de logs agregados; no publica eventos ni modifica páginas.', flush=True)
    print('AHORA: editar la página 3 en BookStack, agregar una línea "Prueba de logs C3" y guardar.', flush=True)
    print('Conservar el texto beta. Espera de hasta 180 s; puede haber varios segundos de sondeo/ingesta.', flush=True)
    deadline, candidates, notified = time.monotonic()+180, set(), set()
    while time.monotonic() < deadline:
        gateway = query('{project="cna",service="gateway"}', start)
        for stamp, record in gateway:
            rid = record.get('request_id', '')
            if (stamp >= start and re.fullmatch('[a-f0-9]{32}', rid)
                    and record.get('status') == 202 and record.get('method') == 'POST'
                    and record.get('path') == '/internal/webhooks/bookstack'):
                candidates.add(rid)
        for rid in sorted(candidates):
            records = query('{project="cna"} | json | request_id="'+rid+'"', max(0, start-5_000_000_000))
            found = select(records, rid)
            signature = (rid, tuple(sorted(found)))
            if signature not in notified:
                print('request_id:', rid, '; componentes observados:', ', '.join(sorted(found)), flush=True)
                notified.add(signature)
            if set(found) == set(EXPECTED):
                print('\nConsulta LogQL para Grafana Explore:', flush=True)
                print('{project="cna"} | json | request_id="'+rid+'"', flush=True)
                for service in EXPECTED:
                    print(json.dumps(found[service][1], ensure_ascii=False), flush=True)
                print(datetime.now(timezone.utc).isoformat(), flush=True)
                print('PASS F7-E10: mismo request_id en gateway, event-bridge, S1 y S2; publicación y procesamiento registrados.', flush=True)
                print('Guardar TXT y captura de la consulta en Grafana/Loki. Esto no acredita todavía la traza F7-E11 ni la alerta F7-E12.', flush=True)
                return
        time.sleep(3)
    raise RuntimeError('No se observaron los cuatro componentes de un webhook nuevo; no declarar F7-E10 aprobado. Revisar entrega del Webhook y agentes.')


if __name__ == '__main__':
    main()
