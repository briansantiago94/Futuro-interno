"""Prueba local reproducible. Solo crea datos sintéticos en un directorio temporal."""
import concurrent.futures
from contextlib import closing
import io
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
TEMP = tempfile.TemporaryDirectory(prefix='futuro-web-integration-')
data = Path(TEMP.name)
os.environ.update(DJANGO_SETTINGS_MODULE='porteria.settings_web',
                  DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
                  DJANGO_ALLOWED_HOSTS='localhost,testserver,127.0.0.1',
                  FUTURO_DATA_DIR=str(data), PYTHONDONTWRITEBYTECODE='1')
import django
django.setup()
from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.test import Client
from flota.models import AppUser
from flota.services.web_backup import create_snapshot, restore_snapshot, validate_snapshot

quiet = io.StringIO()
call_command('migrate', 'flota', '0040', verbosity=0, stdout=quiet)
database = Path(settings.DATABASES['default']['NAME'])
with closing(sqlite3.connect(database)) as sql:
    before = sql.execute('SELECT id, name, password_hash, role, active FROM flota_appuser ORDER BY id').fetchall()
call_command('migrate', verbosity=0, stdout=quiet)
with closing(sqlite3.connect(database)) as sql:
    assert before == sql.execute('SELECT id, name, password_hash, role, active FROM flota_appuser ORDER BY id').fetchall()
assert not AppUser.objects.filter(web_access_enabled=True).exists()
print('PASS: migración 0040 a 0041 conserva registros y bloquea acceso web heredado.', flush=True)
call_command('collectstatic', interactive=False, verbosity=0, stdout=quiet)
password = secrets.token_urlsafe(32)
with patch('flota.management.commands.web_user.getpass.getpass', return_value=password):
    call_command('web_user', 'Synthetic web admin', admin=True, stdout=quiet)
call_command('web_check', stdout=quiet)
from django.core.checks import run_checks
deploy_checks = run_checks(include_deployment_checks=True)
assert not any(issue.level >= 40 for issue in deploy_checks)
print('CHECK DEPLOY: ' + ', '.join(sorted(issue.id for issue in deploy_checks)), flush=True)
client = Client(enforce_csrf_checks=True)
response = client.get('/ingresar/', secure=True)
assert response.status_code == 200
csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
response = client.post('/ingresar/', {'username': 'Synthetic web admin', 'password': password,
    'csrfmiddlewaretoken': csrf}, secure=True, HTTP_ORIGIN='https://testserver')
assert response.status_code == 302, response.status_code
assert client.cookies[settings.SESSION_COOKIE_NAME]['secure']
assert client.cookies[settings.SESSION_COOKIE_NAME]['httponly']
assert client.cookies[settings.CSRF_COOKIE_NAME]['secure']
assert client.get('/usuarios/', secure=True).status_code == 200
assert b'No pedir contrase' not in client.get('/usuarios/', secure=True).content
assert client.get('/admin/', secure=True).status_code == 404
assert client.get('/ingresar/').status_code == 301
assert client.get('/ingresar/', secure=True, HTTP_HOST='invalid.example').status_code == 400
print('PASS: perfil real, autenticación con CSRF, cookies Secure, HTTPS, hosts y pantalla de usuarios.', flush=True)
(Path(settings.MEDIA_ROOT)).mkdir(exist_ok=True)
(Path(settings.MEDIA_ROOT)/'synthetic.txt').write_text('before', encoding='utf-8')
snapshot = create_snapshot()
assert validate_snapshot(snapshot)
with socket.socket() as probe:
    probe.bind(('127.0.0.1', 0))
    port = probe.getsockname()[1]
server_log = (data/'server-test.log').open('w', encoding='utf-8')
server = subprocess.Popen([sys.executable, 'manage.py', 'serve_web', '--port', str(port)],
                          cwd=ROOT, env=os.environ.copy(), stdout=server_log, stderr=server_log)
def request(path):
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', headers={'X-Forwarded-Proto': 'https'})
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.status, response.read()
try:
    for _ in range(60):
        if server.poll() is not None:
            raise RuntimeError('El servidor no pudo iniciar; revisar log temporal.')
        try:
            if request('/health/')[0] == 200:
                break
        except OSError:
            time.sleep(0.25)
    else:
        raise RuntimeError('El servidor no respondió.')
    assert request('/ingresar/')[0] == 200
    assert request('/static/flota/styles.css')[0] == 200
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(request, ['/health/']*24))
    assert all(status == 200 for status, _ in results)
    try:
        restore_snapshot(snapshot)
    except TimeoutError:
        pass
    else:
        raise AssertionError('Se permitió restaurar con servidor activo.')
    duplicate = subprocess.run([sys.executable, 'manage.py', 'serve_web', '--port', str(port+1)],
                              cwd=ROOT, env=os.environ.copy(), capture_output=True, timeout=20)
    assert duplicate.returncode != 0
    print('PASS: Waitress real, estáticos, 24 consultas/8 clientes, bloqueo de segunda instancia y restauración activa.', flush=True)
finally:
    server.terminate()
    server.wait(timeout=15)
    server_log.close()
connections.close_all()
(Path(settings.MEDIA_ROOT)/'synthetic.txt').write_text('after', encoding='utf-8')
restore_snapshot(snapshot)
assert (Path(settings.MEDIA_ROOT)/'synthetic.txt').read_text() == 'before'
assert not AppUser.objects.filter(web_access_enabled=True).exists()
from django.contrib.sessions.models import Session
assert not Session.objects.exists()
print('PASS: restauración completa offline, adjuntos recuperados, cuentas y sesiones invalidadas.', flush=True)
no_secret = os.environ.copy()
no_secret.pop('DJANGO_SECRET_KEY', None)
check = subprocess.run([sys.executable, 'manage.py', 'check'], cwd=ROOT, env=no_secret,
                       capture_output=True, timeout=20)
assert check.returncode != 0
print('PASS: arranque rechazado sin secreto externo.', flush=True)
connections.close_all()
TEMP.cleanup()
