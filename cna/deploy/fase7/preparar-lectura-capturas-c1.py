"""Extraer lineas originales de los TXT archivados para capturas de lectura.

No ejecuta ensayos ni modifica los registros originales. Sin generar imagenes.
"""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT/'cna/docs/evidencias/fase7'
DESTINATION = EVIDENCE/'lectura-capturas'


def read(name):
    return (EVIDENCE/name).read_text(encoding='utf-8-sig').splitlines()


def select(lines, pattern):
    return [line for line in lines if re.search(pattern, line)]


def save(number, sources, lines):
    text = [f'X{number} - LECTURA DEL REGISTRO GUARDADO (NO ES UN ENSAYO NUEVO)',
            'Fuentes: '+', '.join(sources), '']+lines
    (DESTINATION/f'X{number}.txt').write_text('\n'.join(text)+'\n', encoding='utf-8')
    print('Preparada lectura X'+str(number)+': '+str(len(lines))+' lineas seleccionadas.')


def main():
    DESTINATION.mkdir(exist_ok=True)
    name = 'F7-E1-x1-caida-search.txt'
    save(1, [name], select(read(name), r'^Nodo:|^C1/X1|^\d{4}.*\+00:00$|Contenedor original:|COMANDO:|503 observado:|Contenedor nuevo:|Reemplazo healthy|RESULTADO:|MTTR_HTTP_SEGUNDOS|^PASS'))

    name = 'F7-E2-x2-auditoria.txt'
    save(2, [name], select(read(name), r'^Nodo:|C1/X2|^ANTES:|S2 DETENIDO|Restauracion de S2 solicitada|^Duracion de pausa|^DESPUES:|^Cola durable:|^RECUPERACION_CONFIRMADA|^Medida desde|^\d{4}.*\+00:00$|^PASS'))

    name = 'F7-E3-x3-export-worker.txt'
    save(3, [name], select(read(name), r'F7-E3 / X3|POST HTTP 202|SIGKILL real|Mensaje pendiente:|Worker que completo:|Objeto:|RECUPERACION_CONFIRMADA|Medida desde SIGKILL|PASS X3|^S3 worker: una replica'))

    name = 'F7-E4-x4-caida-vm2.txt'
    rows = read(name)
    lines = select(rows, r'ANTES: diez|CAIDA CONFIRMADA')
    ready = select(rows, r'Nodo VM-2:.*readyz:')
    lines += ready[-1:]
    lines += select(rows, r'DESPUES: nuevo boot_id|cna_.* healthy$|MONOLITO_HTTP_200|RECUPERACION_DESDE_MARCA|VENTANA_DOWN_HASTA|PASS X4')
    lines += ['', 'SALVEDAD: ultimo readyz de auditoria 503; tiempo de 174.870 s hasta diez healthy.',
              'COMPROBACION POSTERIOR COMUNICADA, SIN FECHA/HORA (no altera la medicion anterior):']
    second = 'F7-E4-x4-readyz-posterior.txt'
    lines += select(read(second), r'^808[1-5]:')
    save(4, [name, second], lines)

    name = 'F7-E5-x5-latencia.txt'
    rows = read(name)
    lines = select(rows, r'\+00:00 X5 / F7-E5:')+select(rows, r'^qdisc netem')[:1]
    records = []
    for line in rows:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict): records.append((line, data))
    first = next(data['request_id'] for _, data in records if data.get('message') == 'bookstack_attempt_failed')
    lines += [line for line, data in records if data.get('request_id') == first
              and (data.get('message') == 'bookstack_retry_backoff' or
                   data.get('message') == 'bookstack_attempt_failed' and data.get('attempt') in (1, 3))]
    for kind in ('bookstack_concurrency_rejected', 'bookstack_circuit_open'):
        lines += [line for line, data in records if data.get('message') == kind][:1]
    lines += select(rows, r'Circuito abierto:|RETARDO RETIRADO:')
    for kind in ('bookstack_circuit_half_open', 'bookstack_circuit_closed'):
        lines += [line for line, data in records if data.get('message') == kind][:1]
    lines += select(rows, r'Muestras healthz/login|Hilos del proceso|RECUPERACION_TRAS_RETIRAR_NETEM|PASS X5')
    second = 'PRE-F7-X5-perfil.txt'
    lines += ['', 'RESTAURACION POSTERIOR DEL PERFIL EN VM-1:']
    lines += select(read(second), r'Variables originales restauradas|CIERRE PERFIL')
    save(5, [name, second], lines)
    print('Originales conservados. Los TXT seleccionados no sustituyen los registros completos.')


if __name__ == '__main__':
    main()
