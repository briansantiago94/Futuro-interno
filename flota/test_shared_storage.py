"""Migración, WAL y concurrencia sobre archivos descartables; nunca datos instalados."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
from pathlib import Path
from unittest import TestCase

from .services.process_lock import storage_lock, StorageBusy
from .services.shared_storage import DATABASE, prepare_data, sqlite_backup, restore_offline, snapshot_offline

PROJECT = Path(__file__).resolve().parent.parent
WORKER = PROJECT / 'desktop/backend/desktop_wsgi.py'


@contextmanager
def connect(*args, **kwargs):
    with closing(sqlite3.connect(*args, **kwargs)) as connection:
        with connection:
            yield connection


def fixture(folder, value):
    folder.mkdir(parents=True, exist_ok=True)
    with connect(folder / DATABASE) as db:
        db.executescript('CREATE TABLE django_migrations(id INTEGER); CREATE TABLE flota_appuser(id INTEGER);'
                         'CREATE TABLE flota_movement(id INTEGER, value TEXT);')
        db.execute('INSERT INTO flota_movement VALUES(1, ?)', (value,))
    (folder / 'media').mkdir()
    (folder / 'media/proof.txt').write_text(value)
    (folder / 'config').mkdir()
    (folder / 'config/settings.json').write_text(json.dumps({'application_name': value}))


def value(folder):
    with connect(folder / DATABASE) as db:
        return db.execute('SELECT value FROM flota_movement').fetchone()[0]


class SharedMigrationTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.seed = self.base / 'seed'
        self.shared = self.base / 'shared'
        fixture(self.seed, 'semilla')

    def test_single_legacy_migrates_media_config_and_keeps_original(self):
        old = self.base / 'Garita/AppData/Roaming/futuro-construcciones-desktop'
        fixture(old, 'Garita')
        result = prepare_data(self.shared, self.seed, profiles=[old])
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(value(self.shared), 'Garita')
        self.assertEqual(value(old), 'Garita')
        self.assertEqual((self.shared / 'media/proof.txt').read_text(), 'Garita')
        secret = (self.shared / 'config/secret_key').read_text()
        prepare_data(self.shared, self.seed, profiles=[old])
        self.assertEqual(secret, (self.shared / 'config/secret_key').read_text())
        self.assertEqual(value(self.shared), 'Garita')

    def test_two_legacy_bases_require_choice_and_never_merge(self):
        old_a, old_b = self.base / 'Garita', self.base / 'Santiago'
        fixture(old_a, 'a')
        fixture(old_b, 'b')
        result = prepare_data(self.shared, self.seed, profiles=[old_a, old_b])
        self.assertEqual(result['status'], 'selection_required')
        self.assertFalse((self.shared / DATABASE).exists())
        prepare_data(self.shared, self.seed, profiles=[old_a, old_b], selection='1')
        self.assertEqual(value(self.shared), 'b')
        self.assertEqual(value(old_a), 'a')
        self.assertEqual(value(old_b), 'b')
        self.assertTrue((Path(result['candidates'][0]['snapshot']) / DATABASE).exists())

    def test_nested_configuration_survives_load_and_update(self):
        from .services.paths import load_local_settings, update_local_settings
        settings_file = self.seed / 'config/settings.json'
        nested = {'attendance_schedules': {'morning': {'horaEntrada': '07:30'}}, 'application_name': 'Fixture'}
        settings_file.write_text(json.dumps(nested))
        with patch('flota.services.paths.settings_file', return_value=settings_file), \
                patch('flota.services.paths.storage_dir', return_value=self.seed):
            self.assertEqual(load_local_settings()['attendance_schedules'], nested['attendance_schedules'])
            update_local_settings({'application_name': 'Fixture 2'})
        self.assertEqual(json.loads(settings_file.read_text())['attendance_schedules'], nested['attendance_schedules'])

    def test_existing_shared_base_needs_validation_and_is_not_overwritten(self):
        fixture(self.shared, 'existente')
        result = prepare_data(self.shared, self.seed, profiles=[])
        self.assertEqual(result['status'], 'existing_confirmation_required')
        self.assertEqual(value(self.shared), 'existente')
        prepare_data(self.shared, self.seed, profiles=[], selection='existing')
        self.assertEqual(value(self.shared), 'existente')

    def test_corrupt_legacy_blocks_seed_fallback(self):
        old = self.base / 'bad'
        old.mkdir()
        (old / DATABASE).write_bytes(b'not a database')
        with self.assertRaises((RuntimeError, sqlite3.DatabaseError)):
            prepare_data(self.shared, self.seed, profiles=[old])
        self.assertFalse((self.shared / DATABASE).exists())

    def test_snapshot_includes_committed_wal(self):
        with connect(self.seed / DATABASE) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute("UPDATE flota_movement SET value='WAL confirmado'")
            writer.commit()
            sqlite_backup(self.seed / DATABASE, self.base / 'snapshot' / DATABASE)
            self.assertEqual(value(self.base / 'snapshot'), 'WAL confirmado')

    def test_full_backup_restores_database_media_and_config(self):
        prepare_data(self.shared, self.seed, profiles=[])
        target = self.base / 'full-snapshot'
        snapshot_offline(self.shared, target)
        with connect(self.shared / DATABASE) as db:
            db.execute("UPDATE flota_movement SET value='nuevo'")
        (self.shared / 'media/proof.txt').write_text('nuevo')
        restore_offline(self.shared, target)
        self.assertEqual(value(self.shared), 'semilla')
        self.assertEqual((self.shared / 'media/proof.txt').read_text(), 'semilla')
        self.assertEqual(json.loads((self.shared / 'config/settings.json').read_text())['application_name'], 'semilla')
        self.assertTrue(list((self.shared / 'backups').glob('antes-restaurar-*')))
        previous = next((self.shared / 'backups').glob('antes-restaurar-*'))
        restore_offline(self.shared, previous)
        self.assertEqual(value(self.shared), 'nuevo')

    def test_interrupted_restore_recovers_original_snapshot(self):
        prepare_data(self.shared, self.seed, profiles=[])
        target = self.base / 'full-snapshot'
        snapshot_offline(self.shared, target)
        (self.shared / 'media').rename(self.shared / '.restore-previous-media')
        (self.shared / '.restore-in-progress.json').write_text(json.dumps({'previous': str(target), 'source': 'interrumpido'}))
        with self.assertRaises(RuntimeError):
            prepare_data(self.shared, self.seed, profiles=[])
        restore_offline(self.shared, target)
        self.assertEqual((self.shared / 'media/proof.txt').read_text(), 'semilla')
        self.assertFalse((self.shared / '.restore-in-progress.json').exists())

    def test_modified_snapshot_is_rejected_without_changing_current_data(self):
        prepare_data(self.shared, self.seed, profiles=[])
        target = self.base / 'full-snapshot'
        snapshot_offline(self.shared, target)
        (target / 'media/proof.txt').write_text('modificado')
        with self.assertRaises(RuntimeError):
            restore_offline(self.shared, target)
        self.assertEqual(value(self.shared), 'semilla')

    def test_shared_lease_blocks_restore_and_crash_releases_lock(self):
        self.shared.mkdir()
        script = ('import sys,time;from flota.services.process_lock import storage_lock;'
                  'c=storage_lock(sys.argv[1],".runtime.lock",shared=True);c.__enter__();'
                  'print("locked",flush=True);time.sleep(60)')
        child = subprocess.Popen([sys.executable, '-c', script, str(self.shared)],
                                 cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), 'locked')
            with self.assertRaises(StorageBusy):
                restore_offline(self.shared, self.seed / DATABASE)
        finally:
            child.kill()
            child.communicate(timeout=10)
        with storage_lock(self.shared, '.runtime.lock', timeout=0):
            pass


class ConcurrentWorkerTests(TestCase):
    def test_two_workers_start_write_notify_and_refuse_mixed_versions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = {**os.environ, 'FUTURO_DATA_DIR': temp, 'FUTURO_APP_VERSION': '1.3.0',
                   'DJANGO_SETTINGS_MODULE': 'porteria.settings', 'DJANGO_DEBUG': '0',
                   'DJANGO_SECRET_KEY': 'synthetic-only-' * 5, 'PYTHONDONTWRITEBYTECODE': '1'}
            processes = []
            def start(version='1.3.0'):
                log = open(root / ('worker-' + str(len(processes)) + '.log'), 'w')
                child = subprocess.Popen([sys.executable, str(WORKER), '--worker'], cwd=PROJECT,
                                         env={**env, 'FUTURO_APP_VERSION': version}, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=log, text=True, encoding='utf-8')
                processes.append((child, log))
                return child
            def request(child, identifier):
                child.stdin.write(json.dumps({'id': identifier, 'type': 'changes'}) + '\n')
                child.stdin.flush()
                return json.loads(child.stdout.readline())['result']['revision']
            try:
                first, second = start(), start()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    responses = [pool.submit(child.stdout.readline) for child in (first, second)]
                    self.assertTrue(all(json.loads(future.result(timeout=90))['type'] == 'ready' for future in responses))
                initial = [request(first, 1), request(second, 1)]
                db = root / DATABASE
                with connect(db) as connection:
                    self.assertEqual(connection.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
                    connection.execute('CREATE TABLE concurrency_proof(id INTEGER PRIMARY KEY, value TEXT)')
                def write(prefix):
                    with connect(db, timeout=30) as connection:
                        for index in range(50):
                            connection.execute('INSERT INTO concurrency_proof(value) VALUES(?)', (f'{prefix}-{index}',))
                            connection.commit()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    list(pool.map(write, ['garita', 'santiago']))
                with connect(db) as connection:
                    self.assertEqual(connection.execute('SELECT COUNT(*) FROM concurrency_proof').fetchone()[0], 100)
                    self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                self.assertGreater(request(first, 2), initial[0])
                self.assertGreater(request(second, 2), initial[1])
                mixed = start('1.3.1')
                mixed.communicate(timeout=30)
                self.assertNotEqual(mixed.returncode, 0)
            finally:
                for child, log in processes:
                    if child.poll() is None:
                        child.stdin.close()
                        try:
                            child.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            child.kill()
                            child.wait(timeout=10)
                    child.stdout.close()
                    log.close()
