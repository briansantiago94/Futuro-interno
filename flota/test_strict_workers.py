"""Dos motores reales compiten con el mismo formulario: solo uno puede confirmar."""
import base64
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from unittest import TestCase
from urllib.parse import urlencode

from .services.shared_storage import prepare_data, DATABASE
from .services.backup_policy import LAST_SAVE

PROJECT = Path(__file__).resolve().parent.parent


class StrictWorkerRaceTests(TestCase):
    def test_two_stale_forms_allow_exactly_one_write_and_backup_committed_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            prepare_data(root, PROJECT / 'desktop/seed', profiles=[])
            # Una copia Git limpia no incluye la semilla binaria ignorada.
            # Crear el esquema de la prueba sin depender de archivos externos.
            setup_env = {**os.environ, 'FUTURO_DATA_DIR': temp,
                         'DJANGO_SETTINGS_MODULE': 'porteria.settings',
                         'DJANGO_SECRET_KEY': (root / 'config/secret_key').read_text().strip()}
            subprocess.run([sys.executable, str(PROJECT / 'manage.py'), 'migrate', '--noinput'],
                           env=setup_env, cwd=PROJECT, check=True, capture_output=True)
            (root / '.app-version').write_text('1.3.0')
            legacy = root / 'backups/legacy'
            legacy.mkdir(parents=True)
            (legacy / 'old.db').write_bytes(b'copia obsoleta')
            with closing(sqlite3.connect(root / DATABASE)) as db:
                user = db.execute("SELECT id FROM flota_appuser WHERE role='admin' LIMIT 1").fetchone()[0]
                db.execute('UPDATE flota_appuser SET requires_password=0, active=1 WHERE id=?', (user,))
                db.commit()
            env = {**os.environ, 'FUTURO_DATA_DIR': temp, 'FUTURO_APP_VERSION': '1.4.0',
                   'FUTURO_BACKUP_POLICY': '1', 'FUTURO_SHARED_DATA': '1', 'DJANGO_DEBUG': '0',
                   'DJANGO_SETTINGS_MODULE': 'porteria.settings',
                   'DJANGO_SECRET_KEY': (root / 'config/secret_key').read_text().strip()}
            clients = []
            try:
                for index in range(2):
                    log = open(root / f'worker-{index}.log', 'w')
                    process = subprocess.Popen([sys.executable, str(PROJECT / 'desktop/backend/desktop_wsgi.py'), '--worker'],
                                               env=env, cwd=PROJECT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                               stderr=log, text=True, encoding='utf-8')
                    clients.append({'process': process, 'log': log, 'cookies': {}, 'id': 0})
                with ThreadPoolExecutor(max_workers=2) as pool:
                    ready = [pool.submit(client['process'].stdout.readline) for client in clients]
                    for item in ready:
                        self.assertEqual(json.loads(item.result(timeout=60))['type'], 'ready')

                def request(client, method, path, fields=None):
                    client['id'] += 1
                    headers = {'content-type': 'application/x-www-form-urlencoded', 'origin': 'futuro://app',
                               'cookie': '; '.join(f'{key}={value}' for key, value in client['cookies'].items())}
                    payload = {'id': client['id'], 'type': 'request', 'method': method, 'path': path,
                               'headers': headers, 'body': base64.b64encode(urlencode(fields or {}).encode()).decode()}
                    process = client['process']
                    process.stdin.write(json.dumps(payload) + '\n')
                    process.stdin.flush()
                    response = json.loads(process.stdout.readline())
                    self.assertTrue(response['ok'], response)
                    result = response['result']
                    for key, value in result['headers']:
                        if key.lower() == 'set-cookie':
                            cookie = SimpleCookie()
                            cookie.load(value)
                            client['cookies'].update({name: morsel.value for name, morsel in cookie.items()})
                    return result

                def tokens(response):
                    html = base64.b64decode(response['body']).decode()
                    return {key: re.search(r'name="' + key + r'" value="([^"]+)"', html)[1]
                            for key in ('csrfmiddlewaretoken', '_futuro_revision')}

                for client in clients:
                    fields = tokens(request(client, 'GET', '/ingresar/'))
                    fields['user_id'] = user
                    self.assertEqual(request(client, 'POST', '/ingresar/', fields)['status'], 302)
                fields = [tokens(request(client, 'GET', '/vehiculos/nuevo/')) for client in clients]
                for index in range(2):
                    fields[index].update(name=f'RACE_{index}', identifier=f'RACE_{index}', kind='camion', active='on')
                with ThreadPoolExecutor(max_workers=2) as pool:
                    responses = list(pool.map(lambda index: request(clients[index], 'POST', '/vehiculos/nuevo/', fields[index]), range(2)))
                self.assertEqual(sorted(item['status'] for item in responses), [302, 409])
                with closing(sqlite3.connect(root / DATABASE)) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM flota_vehicle WHERE name LIKE 'RACE_%'").fetchone()[0], 1)
                self.assertFalse(legacy.exists())
                self.assertTrue(list((root / 'backups/pre-upgrade').glob('1.3.0--*')))
            finally:
                for client in clients:
                    process = client['process']
                    if process.poll() is None:
                        process.stdin.close()
                        try:
                            process.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=10)
                    process.stdout.close()
                    client['log'].close()
            with closing(sqlite3.connect(root / 'backups' / LAST_SAVE)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM flota_vehicle WHERE name LIKE 'RACE_%'").fetchone()[0], 1)
