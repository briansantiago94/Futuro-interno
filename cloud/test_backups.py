import gzip
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import timedelta
from unittest.mock import patch
from django.core.files.storage import FileSystemStorage
from django.core.signals import request_finished
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, RequestFactory, override_settings
from django.utils import timezone
from flota.models import AppUser, FrequentDriver, Vehicle, Movement, ConcreteDelivery, WorkSite
from decimal import Decimal
from flota.services.suggestions import canonical_key, ranked_suggestions
from . import backup_views, backups
from .security import client_ip


class BackupRoundTripTests(TransactionTestCase):
    def test_sqlite_roundtrip_preserves_ids_values_and_is_idempotent(self):
        user = AppUser.objects.create(name='Snapshot', role='admin')
        driver = FrequentDriver.objects.create(name='Fernando P', active=True)
        original_user = AppUser.objects.filter(pk=user.pk).values().get()
        path, counts = backups.export_sqlite()
        try:
            self.assertGreater(sum(counts.values()), 0)
            FrequentDriver.objects.filter(pk=driver.pk).update(name='Cambio cloud')
            AppUser.objects.filter(pk=user.pk).update(session_version='00000000-0000-0000-0000-000000000001')
            backups.import_records(path)
            backups.import_records(path)
            driver.refresh_from_db()
            self.assertEqual(driver.name, 'Fernando P')
            # Las credenciales y la versión de sesión de la web nunca se pisan desde un archivo.
            current = AppUser.objects.filter(pk=user.pk).values().get()
            self.assertEqual(str(current['session_version']), '00000000-0000-0000-0000-000000000001')
            self.assertEqual({k: v for k, v in current.items() if k != 'session_version'},
                             {k: v for k, v in original_user.items() if k != 'session_version'})
            self.assertEqual(FrequentDriver.objects.filter(pk=driver.pk).count(), 1)
            newer = FrequentDriver.objects.create(name='Nuevo')
            self.assertGreater(newer.pk, driver.pk)
        finally:
            path.unlink(missing_ok=True)

    def test_invalid_foreign_key_rolls_back_import(self):
        driver = FrequentDriver.objects.create(name='Original')
        path, _ = backups.export_sqlite()
        try:
            with closing(sqlite3.connect(path)) as source:
                source.execute('UPDATE flota_frequentdriver SET name = ? WHERE id = ?', ['Alterado', driver.pk])
                source.execute('DROP TABLE flota_appuser')
                source.commit()
            with self.assertRaises(ValueError):
                backups.import_records(path)
            driver.refresh_from_db()
            self.assertEqual(driver.name, 'Original')
        finally:
            path.unlink(missing_ok=True)

    def test_json_roundtrip(self):
        driver = FrequentDriver.objects.create(name='José')
        path, _ = backups.export_json()
        try:
            FrequentDriver.objects.filter(pk=driver.pk).update(name='Cambió')
            backups.import_records(path)
            driver.refresh_from_db()
            self.assertEqual(driver.name, 'José')
        finally:
            path.unlink(missing_ok=True)

    def test_sqlite_preserves_relations_timestamps_booleans_and_decimals(self):
        vehicle = Vehicle.objects.create(name='Unidad QA', identifier='QA123', tracks_mileage=False)
        site = WorkSite.objects.create(name='Obra QA')
        site.toll_vehicles.add(vehicle)
        now = timezone.now()
        movement = Movement.objects.create(vehicle=vehicle, driver_name='José P', destination='Obra QA',
            departure_at=now-timedelta(hours=2), return_at=now, time_is_uncertain=True)
        concrete = ConcreteDelivery.objects.create(remittance_number='R-123', cubic_meters=Decimal('12.35'), destination='Obra QA')
        before = Movement.objects.filter(pk=movement.pk).values().get()
        path, _ = backups.export_sqlite()
        try:
            site.toll_vehicles.clear()
            Movement.objects.filter(pk=movement.pk).update(time_is_uncertain=False, departure_at=now)
            ConcreteDelivery.objects.filter(pk=concrete.pk).update(cubic_meters=Decimal('1.00'))
            backups.import_records(path)
            self.assertEqual(Movement.objects.filter(pk=movement.pk).values().get(), before)
            self.assertEqual(list(site.toll_vehicles.values_list('pk', flat=True)), [vehicle.pk])
            concrete.refresh_from_db()
            self.assertEqual(concrete.cubic_meters, Decimal('12.35'))
        finally:
            path.unlink(missing_ok=True)

    def test_canonical_catalog_name(self):
        self.assertEqual(canonical_key(' Férnando.P '), canonical_key('Fernando P'))
        FrequentDriver.objects.create(name='Fernando P', active=True)
        self.assertIn('Fernando P', ranked_suggestions('driver'))

    def test_vercel_ip_ignores_spoofed_forwarded_for(self):
        request = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1',
            HTTP_X_FORWARDED_FOR='1.2.3.4', HTTP_X_VERCEL_FORWARDED_FOR='203.0.113.9')
        with patch.dict('os.environ', {'VERCEL': '1'}):
            self.assertEqual(client_ip(request), '203.0.113.9')
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(client_ip(request), '127.0.0.1')

    def test_download_redacts_credentials_and_omits_sessions(self):
        from django.contrib.sessions.backends.db import SessionStore
        user = AppUser.objects.create(name='Con clave', role='operator')
        user.set_password('Strong-test-2847-redact')
        user.save()
        session = SessionStore()
        session['app_user_id'] = user.pk
        session.save()
        path, counts = backups.export_sqlite()
        try:
            with closing(sqlite3.connect(path)) as db:
                hashes = [row[0] for row in db.execute('SELECT password_hash FROM flota_appuser')]
                sessions = db.execute('SELECT COUNT(*) FROM django_session').fetchone()[0]
            self.assertTrue(hashes)
            self.assertEqual(set(hashes), {''})
            self.assertEqual(sessions, 0)
        finally:
            path.unlink(missing_ok=True)
        internal, _ = backups.export_sqlite(redact=False)
        try:
            with closing(sqlite3.connect(internal)) as db:
                stored = db.execute('SELECT password_hash FROM flota_appuser WHERE id = ?', [user.pk]).fetchone()[0]
            self.assertEqual(stored, user.password_hash)
        finally:
            internal.unlink(missing_ok=True)

    def test_import_never_grants_access_or_ownership(self):
        owner = AppUser.objects.filter(is_owner=True).first() or AppUser.objects.create(name='Santiago', role='admin')
        self.assertTrue(owner.is_owner)
        path, _ = backups.export_sqlite(redact=False)
        try:
            with closing(sqlite3.connect(path)) as db:
                db.execute("UPDATE flota_appuser SET role='admin', permissions=NULL, active=1, password_hash='x' WHERE id != ?", [owner.pk])
                db.execute("INSERT INTO flota_appuser (id, name, role, requires_password, password_hash, photo, active, permissions, "
                           "web_access_enabled, session_version, mfa_secret, mfa_last_counter, is_owner, must_change_password) "
                           "VALUES (9001, 'santiago', 'admin', 1, 'pbkdf2_sha256$1$x$y', '', 1, NULL, 1, ?, '', -1, 1, 0)",
                           ['0' * 32])
                db.commit()
            before = {row['id']: row for row in AppUser.objects.values()}
            backups.import_records(path)
            for pk, row in before.items():
                self.assertEqual(AppUser.objects.filter(pk=pk).values().get(), row)
            imported = AppUser.objects.get(pk=9001)
            self.assertEqual((imported.role, imported.permissions, imported.active, imported.password_hash,
                              imported.is_owner, imported.web_access_enabled), ('operator', [], False, '', False, False))
            self.assertNotEqual(imported.name.casefold(), 'santiago')
            self.assertEqual(AppUser.objects.filter(is_owner=True).count(), 1)
        finally:
            path.unlink(missing_ok=True)


class LimitedBucketStorage(FileSystemStorage):
    """Imita el bucket privado de Supabase: rechaza objetos de más de 3 MB."""
    LIMIT = 3 * 1024 * 1024

    def _save(self, name, content):
        if content.size > self.LIMIT:
            raise ValueError('EntityTooLarge')
        return super()._save(name, content)


@override_settings(MEDIA_CONFIGURED=True)
class RemoteBackupCopyTests(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.storage = LimitedBucketStorage(location=self.folder.name)
        patcher = patch('cloud.backup_views.default_storage', self.storage)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Igual que el cliente de pruebas: cerrar la respuesta dispara request_finished,
        # que cerraría la conexión de la transacción del TestCase (falla en PostgreSQL).
        request_finished.disconnect(close_old_connections)
        self.addCleanup(request_finished.connect, close_old_connections)

    def large_backup(self, compressible):
        path = backups.temporary_path('.sqlite3')
        size = 3 * 1024 * 1024 + 700 * 1024
        data = (b'flota_movement|' * (size // 15 + 1))[:size] if compressible else os.urandom(size)
        path.write_bytes(data)
        return path, data

    def download(self, path):
        request = RequestFactory().get('/configuracion/respaldo/')
        with patch('cloud.backup_views.backups.export_sqlite', return_value=(path, {'flota_movement': 1})), \
                self.assertNoLogs('cloud.backup_views', level='ERROR'):
            response = backup_views.download(request)
        body = b''.join(response.streaming_content)
        response.close()
        self.assertEqual(response.status_code, 200)
        return body, backups.last_backup()

    def restored(self, names):
        self.assertTrue(names)
        joined = b''
        for name in names:
            self.assertTrue(name.startswith('respaldos/'))
            self.assertLessEqual(self.storage.size(name), LimitedBucketStorage.LIMIT)
            with self.storage.open(name) as part:
                joined += part.read()
        return gzip.decompress(joined)

    def test_backup_over_3mb_is_stored_compressed(self):
        path, data = self.large_backup(compressible=True)
        body, latest = self.download(path)
        self.assertEqual(body, data)
        self.assertEqual(len(latest['storage_parts']), 1)
        self.assertTrue(latest['storage_name'].endswith('.sqlite3.gz'))
        self.assertEqual(self.restored(latest['storage_parts']), data)
        self.assertFalse(path.exists())

    def test_incompressible_backup_over_3mb_is_split_in_parts(self):
        path, data = self.large_backup(compressible=False)
        body, latest = self.download(path)
        self.assertEqual(body, data)
        self.assertGreater(len(latest['storage_parts']), 1)
        self.assertEqual(latest['storage_name'], latest['storage_parts'][0])
        self.assertTrue(all('.sqlite3.gz.parte' in name for name in latest['storage_parts']))
        self.assertEqual(self.restored(latest['storage_parts']), data)

    def test_failed_part_removes_incomplete_copy(self):
        path, data = self.large_backup(compressible=False)
        original = self.storage._save
        calls = []

        def failing_save(name, content):
            calls.append(name)
            if len(calls) == 2:
                raise ValueError('EntityTooLarge')
            return original(name, content)

        try:
            with patch.object(self.storage, '_save', failing_save), self.assertRaises(ValueError):
                backup_views.persist_backup(path)
            self.assertEqual(len(calls), 2)
            self.assertFalse(self.storage.exists(calls[0]))
            self.assertEqual(self.storage.listdir('respaldos')[1], [])
        finally:
            path.unlink(missing_ok=True)
