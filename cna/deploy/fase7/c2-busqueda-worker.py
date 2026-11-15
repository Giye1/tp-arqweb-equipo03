"""F7-E6: cuatro escenarios ab sobre HTTPS, sin registrar cabeceras privadas."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import http.client
from http.cookiejar import MozillaCookieJar
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import time
from urllib.request import Request

CASES = {'monolito-c10': ('bookstack.local', '/search?term=beta', 10),
         's1-c10': ('api.bookstack.local', '/v2/search?q=beta&entity_type=page', 10),
         'monolito-c50': ('bookstack.local', '/search?term=beta', 50),
         's1-c50': ('api.bookstack.local', '/v2/search?q=beta&entity_type=page', 50)}


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def public_summary(raw):
    # ab -v3 puede imprimir Cookie/Set-Cookie/cabeceras/cuerpo: nunca persistirlo.
    starts = list(re.finditer(r'(?m)^Server Software:', raw))
    assert starts, 'ab no produjo un resumen; no se imprime su salida privada.'
    summary = raw[starts[-1].start():].strip()
    assert re.search(r'(?m)^Complete requests:\s*\d+', summary), 'Resumen de ab incompleto.'
    return summary


def parse_ab(raw):
    summary = public_summary(raw)
    def number(name, integer=False, optional=False):
        match = re.search(r'(?m)^'+re.escape(name)+r':\s*([\d.]+)', summary)
        if not match and optional: return 0
        assert match, 'Falta campo de ab: '+name
        return int(match[1]) if integer else float(match[1])
    codes = Counter(re.findall(r'(?:LOG: Response code = |WARNING: Response code not 2xx \()(\d{3})', raw))
    complete = number('Complete requests', True)
    duration = number('Time taken for tests')
    assert duration > 0
    percentiles = {}
    for percent, milliseconds in re.findall(r'(?m)^\s*(50|95|99)%\s+(\d+)', summary):
        percentiles['p'+percent+'_ms'] = int(milliseconds)
    assert len(percentiles) == 3, 'Faltan percentiles de ab.'
    return dict(complete=complete, seconds=duration, concurrency=number('Concurrency Level', True),
                failed_requests=number('Failed requests', True),
                non_2xx=number('Non-2xx responses', True, True),
                total_rps=number('Requests per second'), http_codes=dict(codes),
                status_count_matches_complete=sum(codes.values()) == complete,
                http_200_rps=(codes['200']/duration if sum(codes.values()) == complete else None),
                **percentiles), summary


def cookie_header(path, url):
    assert path.is_file() and not path.is_symlink(), 'Falta sesion privada; ejecutar c2-autenticar-worker.py.'
    assert path.stat().st_uid == 0 and path.stat().st_mode & 0o077 == 0, 'La sesion debe ser privada de root.'
    jar = MozillaCookieJar(str(path))
    jar.load(ignore_discard=True, ignore_expires=False)
    request = Request(url)
    jar.add_cookie_header(request)
    header = request.get_header('Cookie')
    assert header and '\r' not in header and '\n' not in header, 'Sesion ausente, vencida o invalida.'
    return header


def docker(*args):
    r = subprocess.run(['docker', *args], text=True, capture_output=True, timeout=20)
    assert r.returncode == 0, 'No se pudo consultar S1.'
    return r.stdout.strip()


def display_summary(folder):
    rows = []
    for name in CASES:
        matches = sorted(folder.glob(name+'-*.json'))
        if not matches:
            print('Falta escenario:', name)
            continue
        rows.append(json.loads(matches[-1].read_text()))
    print('F7-E6 - RESULTADOS DE BUSQUEDA CON ab (1000 solicitudes por escenario)')
    print('Caso           c    HTTP200  HTTP429  HTTP503  Fallos   RPS total   RPS 200    p95 ms')
    for row in rows:
        codes = row['http_codes']
        success = '-' if row['http_200_rps'] is None else '%.2f' % row['http_200_rps']
        print('%-14s %-4s %-8s %-8s %-8s %-8s %-11.2f %-10s %s' % (row['case'], row['concurrency'],
              codes.get('200', 0), codes.get('429', 0), codes.get('503', 0), row['failed_requests'],
              row['total_rps'], success, row['p95_ms']))
    print('RPS total incluye rechazos; RPS 200 solo respuestas HTTP 200. Percentiles de todas las respuestas.')
    print('Referencia Fase 4: /login, c=10, n=1000, 50.35 req/s, 0 failed requests; operacion distinta.')
    if len(rows) == 4:
        assert all(row['complete'] == 1000 and row['postcheck_ok'] and row['ab_exit'] == 0 for row in rows), 'Hay escenarios incompletos; revisar los TXT/JSON.'
        say('Cuatro escenarios registrados. F7-E6 disponible para revisar e interpretar; F7-E7/F7-E8 siguen independientes.')


def main():
    import pwd
    parser = argparse.ArgumentParser()
    parser.add_argument('case', choices=[*CASES, 'resumen'])
    args = parser.parse_args()
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'cna-node1', 'Ejecutar con sudo python3 solo en VM-2.'
    account = pwd.getpwnam(os.environ.get('SUDO_USER', 'arqweb'))
    folder = Path(account.pw_dir)/'F7-C2-busqueda'
    folder.mkdir(mode=0o755, exist_ok=True)
    os.chown(folder, account.pw_uid, account.pw_gid)
    if args.case == 'resumen':
        display_summary(folder)
        return
    assert shutil.which('ab')
    helper = Path(__file__).with_name('c2-autenticar-worker.py')
    spec = importlib.util.spec_from_file_location('c2_auth', helper)
    auth = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(auth)
    ids = docker('ps', '--filter', 'label=com.docker.swarm.service.name=cna_search', '-q').split()
    assert len(ids) == 1
    ca = docker('exec', ids[0], 'cat', '/run/configs/bookstack-ca.crt')
    key = docker('exec', ids[0], 'cat', '/run/secrets/search_api_key')
    assert key and '\r' not in key and '\n' not in key
    tls = ssl.create_default_context(cadata=ca)
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3
    host, path, concurrency = CASES[args.case]
    private_cookie = cookie_header(Path('/run/cna-c2/native-cookies.txt'), auth.BASE+'/search?term=beta')

    class Gateway(http.client.HTTPSConnection):
        def connect(self):
            self.sock = self._context.wrap_socket(socket.create_connection(('192.168.145.129', 443), timeout=self.timeout), server_hostname=self.host)

    def check():
        c = Gateway(host, timeout=15, context=tls)
        try:
            c.request('GET', path, headers={'Cookie': private_cookie} if host == 'bookstack.local' else {'X-API-Key': key})
            r = c.getresponse()
            body = r.read()
            if r.status != 200: return False
            if host == 'bookstack.local': return auth.has_control_result(body.decode('utf-8'))
            return any(item.get('entity_id') == 3 for item in json.loads(body).get('items', []))
        finally: c.close()

    assert check(), 'La busqueda previa no entrega pagina 3/beta con HTTP 200; renovar sesion o revisar S1.'
    run = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    tag = args.case+'-'+run
    csv_path = folder/(tag+'.csv')
    call = ['ab', '-n', '1000', '-c', str(concurrency), '-l', '-s', '15', '-r', '-v', '3',
            '-e', str(csv_path), '-H', 'Host: '+host, '-H', 'User-Agent: CNA-C2-'+tag]
    call += ['-H', 'Cookie: '+private_cookie] if host == 'bookstack.local' else ['-H', 'X-API-Key: '+key]
    call += ['https://192.168.145.129'+path]
    # Dos GET verifican ab y su tabla de percentiles (ab no la imprime con n=1).
    warmup = call.copy()
    warmup[warmup.index('-n')+1] = '2'
    warmup[warmup.index('-c')+1] = '1'
    csv_index = warmup.index('-e')
    del warmup[csv_index:csv_index+2]
    probe = subprocess.run(warmup, text=True, capture_output=True, timeout=40, env=dict(os.environ, LC_ALL='C'))
    probe_values, _ = parse_ab(probe.stdout)
    assert probe.returncode == 0 and probe_values['complete'] == 2 and probe_values['failed_requests'] == 0 and probe_values['http_codes'] == {'200': 2}, 'ab no confirma HTTP 200 autenticado; no se inicia carga.'
    say('PREPARADO', args.case, '; 1000 GET; concurrencia:', concurrency, '; entrada HTTPS Nginx VM-1.')
    while input('Con los dos monitores htop abiertos, escribe INICIAR para esta medicion: ').strip().upper() != 'INICIAR':
        say('Esperando INICIAR; aun no se genera carga.')
    time.sleep(3)
    started = datetime.now(timezone.utc).isoformat()
    say('CARGA ACTIVA:', args.case, '- AHORA capturar htop de VM-1 y VM-2.')
    # No imprimir call: contiene cabeceras privadas. Tampoco persistir salida -v3.
    try:
        r = subprocess.run(call, text=True, capture_output=True, timeout=240,
                           env=dict(os.environ, LC_ALL='C'))
    except subprocess.TimeoutExpired:
        raise RuntimeError('ab excedio 240 s; salida privada descartada, revisar servicios. No se publica un resultado parcial como completo.') from None
    ended = datetime.now(timezone.utc).isoformat()
    values, summary = parse_ab(r.stdout)
    # Validacion posterior tras permitir vaciar la rafaga del limitador.
    postcheck = False
    for _ in range(12):
        time.sleep(3)
        try:
            if check():
                postcheck = True
                break
        except (OSError, ValueError):
            pass
    result = dict(case=args.case, generator='cna-node1', target_host=host, path=path,
                  started_at=started, ended_at=ended, requested=1000, keepalive=False,
                  variable_length_allowed=True, protections_changed=False, ab_exit=r.returncode,
                  postcheck_ok=postcheck, tls_precheck_verified=True, **values)
    # Solo resumen y contadores. La salida de cabeceras queda en memoria y se descarta.
    text = '\n'.join([f'F7-E6 / C2 - {args.case}', 'Generador: cna-node1; entrada: Nginx de VM-1 por HTTPS.',
        'Inicio UTC: '+started, 'Fin UTC: '+ended, 'Cabeceras y cuerpos privados omitidos.', '', summary, '',
        'Codigos HTTP observados: '+json.dumps(values['http_codes']),
        'RPS HTTP 200: '+str(values['http_200_rps']),
        'Comprobacion posterior pagina 3/beta HTTP 200: '+str(postcheck),
        'Percentiles de ab incluyen todas las respuestas, tambien rechazos.',
        'TLS/CA/nombres verificados antes y despues; ab negocia HTTPS con Host/SNI del destino.',
        'No se cambio rate limiting ni el limite de concurrencia de S1.'])+'\n'
    # Comprobacion adicional: nunca escribir una cookie o clave literal en las evidencias.
    cookie_values = [part.split('=', 1)[1].strip() for part in private_cookie.split(';') if '=' in part]
    assert private_cookie not in text and key not in text and all(value not in text for value in cookie_values if value)
    (folder/(tag+'.txt')).write_text(text, encoding='utf-8')
    (folder/(tag+'.json')).write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    for file in folder.glob(tag+'.*'): os.chmod(file, 0o644)
    print(text, flush=True)
    print('RESUMEN PARA CAPTURA F7-E6:', args.case, flush=True)
    print('Inicio:', started, '; fin:', ended, flush=True)
    print('Concurrencia:', concurrency, '; completadas:', values['complete'], '; failed requests:', values['failed_requests'], flush=True)
    print('HTTP:', json.dumps(values['http_codes']), '; RPS total:', values['total_rps'], '; RPS HTTP 200:', values['http_200_rps'], flush=True)
    print('p50/p95/p99 ms (todas las respuestas):', values['p50_ms'], values['p95_ms'], values['p99_ms'], flush=True)
    say('Archivos publicables de resultado:', folder/(tag+'.txt'), 'y JSON/CSV del mismo nombre.')
    assert r.returncode == 0 and values['complete'] == 1000 and postcheck, 'La medicion requiere revision; se conservaron los resultados sin cabeceras privadas.'
    assert not any(values['http_codes'].get(code) for code in ('301', '302', '303', '401', '403')), 'Hubo redireccion o fallo de autenticacion; no usar como comparacion valida.'
    if not values['status_count_matches_complete']:
        say('ADVERTENCIA: recuento de estados distinto de Complete requests; no se calcula RPS 200.')
    say('MEDICION REGISTRADA:', args.case, '; no se declara C2 completo con un solo escenario.')


if __name__ == '__main__': main()
