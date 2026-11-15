"""Preparar busquedas autenticas para C2 desde VM-2; no genera carga."""
from datetime import datetime, timezone
import getpass
from html.parser import HTMLParser
import http.client
from http.cookiejar import MozillaCookieJar
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import (HTTPSHandler, HTTPCookieProcessor, HTTPRedirectHandler,
                            ProxyHandler, Request, build_opener)

BASE = 'https://bookstack.local'
EXPECTED_PAGE = '/books/pruebas-cna/page/prueba-de-busqueda-cna'
PRIVATE = Path('/run/cna-c2')


def say(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


class Forms(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.current = [], None
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.current = {'action': attrs.get('action', ''), 'method': attrs.get('method', 'get').lower(),
                            'fields': {}, 'names': set()}
        elif tag == 'input' and self.current is not None:
            name = attrs.get('name')
            if name:
                self.current['names'].add(name)
                if attrs.get('type', '').lower() == 'hidden':
                    self.current['fields'][name] = attrs.get('value', '')
        elif tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])

    def handle_endtag(self, tag):
        if tag == 'form' and self.current is not None:
            self.forms.append(self.current)
            self.current = None


def login_form(html):
    parser = Forms()
    parser.feed(html)
    forms = [form for form in parser.forms if form['method'] == 'post'
             and {'email', 'password', '_token'} <= form['names']]
    assert len(forms) == 1, 'No hay un formulario estandar de login unico; no se envian credenciales.'
    form = forms[0]
    assert urljoin(BASE, form['action']) == BASE+'/login', 'Destino del login inesperado; no se envian credenciales.'
    assert form['fields'].get('_token'), 'Falta token CSRF en el formulario.'
    return form['fields']


def has_control_result(html):
    parser = Forms()
    parser.feed(html)
    return any(urlsplit(urljoin(BASE, href)).hostname == 'bookstack.local'
               and urlsplit(urljoin(BASE, href)).path.rstrip('/') == EXPECTED_PAGE
               for href in parser.links)


class SameOrigin(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        parts = urlsplit(urljoin(request.full_url, newurl))
        if parts.scheme != 'https' or parts.netloc != 'bookstack.local':
            raise RuntimeError('Redireccion de login fuera de BookStack; detenida.')
        return super().redirect_request(request, fp, code, message, headers, newurl)


def docker(*args):
    result = subprocess.run(['docker', *args], text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, 'No se pudo leer la configuracion publica o el secreto existente de S1.'
    return result.stdout.strip()


def save_cookies(jar, directory):
    directory.mkdir(mode=0o700, exist_ok=True)
    assert not directory.is_symlink(), 'Directorio privado inesperado.'
    os.chmod(directory, 0o700)
    fd, temporary = tempfile.mkstemp(prefix='native-', dir=directory)
    os.close(fd)
    try:
        jar.save(temporary, ignore_discard=True, ignore_expires=False)
        os.chmod(temporary, 0o600)
        os.replace(temporary, directory/'native-cookies.txt')
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def main():
    assert os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'cna-node1', 'Ejecutar con sudo python3 solo en VM-2 cna-node1.'
    assert shutil.which('ab') and shutil.which('htop'), 'Falta ab o htop en VM-2; comunicar esta salida antes de continuar.'
    assert shutil.which('docker')
    say('PREPARACION C2: autenticacion nativa y lectura S1; sin carga ni cambios de permisos.')
    ids = docker('ps', '--filter', 'label=com.docker.swarm.service.name=cna_search', '-q').split()
    assert len(ids) == 1, 'S1 debe tener un unico contenedor activo.'
    ca = docker('exec', ids[0], 'cat', '/run/configs/bookstack-ca.crt')
    key = docker('exec', ids[0], 'cat', '/run/secrets/search_api_key')
    tls = ssl.create_default_context(cadata=ca)
    tls.minimum_version = tls.maximum_version = ssl.TLSVersion.TLSv1_3

    class VM1(http.client.HTTPSConnection):
        def connect(self):
            assert self.host in ('bookstack.local', 'api.bookstack.local')
            raw = socket.create_connection(('192.168.145.129', 443), timeout=self.timeout)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)

    class NativeHTTPS(HTTPSHandler):
        def https_open(self, request):
            assert urlsplit(request.full_url).netloc == 'bookstack.local'
            return self.do_open(VM1, request, context=tls)

    jar = MozillaCookieJar()
    opener = build_opener(ProxyHandler({}), NativeHTTPS(context=tls),
                          HTTPCookieProcessor(jar), SameOrigin())
    with opener.open(BASE+'/login', timeout=15) as response:
        assert response.status == 200
        fields = login_form(response.read().decode('utf-8'))
    email = getpass.getpass('Correo de tu cuenta de BookStack (oculto): ').strip()
    password = getpass.getpass('Contrasena de ESA cuenta de BookStack (oculta): ')
    assert email and password, 'Datos vacios; no se intenta login.'
    fields.update(email=email, password=password)
    request = Request(BASE+'/login', data=urlencode(fields).encode(),
                      headers={'Content-Type': 'application/x-www-form-urlencoded', 'Referer': BASE+'/login'})
    try:
        with opener.open(request, timeout=15) as response:
            response.read()
    except HTTPError as error:
        code = error.code
        error.close()
        raise RuntimeError('Login HTTP '+str(code)+'; revisar cuenta, CSRF o segundo factor. No se guarda la sesion.') from None
    finally:
        fields.clear()
        del email, password, request
    with opener.open(BASE+'/search?term=beta', timeout=20) as response:
        html = response.read().decode('utf-8')
        assert response.status == 200 and urlsplit(response.geturl()).path == '/search', 'No se autentico la busqueda; revisar correo/contrasena de BookStack.'
        assert has_control_result(html), 'La busqueda nativa no muestra el enlace esperado de pagina 3/beta; no iniciar benchmark.'
    say('Busqueda nativa: HTTP 200, sin redireccion al login; enlace de pagina de control encontrado.')
    connection = VM1('api.bookstack.local', timeout=15, context=tls)
    try:
        connection.request('GET', '/v2/search?q=beta&entity_type=page', headers={'X-API-Key': key})
        response = connection.getresponse()
        data = response.read()
        assert response.status == 200, 'S1 no devuelve HTTP 200; no guardar preparacion como lista.'
        assert any(item.get('entity_id') == 3 for item in json.loads(data).get('items', [])), 'Pagina 3 ausente en S1.'
    finally:
        connection.close()
    save_cookies(jar, PRIVATE)
    say('S1 por gateway: HTTP 200; pagina 3/beta encontrada. TLS 1.3, CA y nombres verificados en ambas comprobaciones.')
    say('Sesion temporal privada en /run/cna-c2/native-cookies.txt, accesible solo a root; no copiar al repositorio.')
    say('No se guardaron contrasenas ni se imprimieron cookies o claves API.')
    say('PASS preparacion C2: ambas busquedas autenticas listas. F7-E6 y la carga c=10/c=50 aun pendientes.')


if __name__ == '__main__':
    main()
