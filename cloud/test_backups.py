import sqlite3
from contextlib import closing
from datetime import timedelta
from unittest.mock import patch
from django.test import TransactionTestCase, RequestFactory
from django.utils import timezone
from flota.models import AppUser, FrequentDriver
from flota.services.suggestions import canonical_key, ranked_suggestions
from . import backups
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
            self.assertEqual(AppUser.objects.filter(pk=user.pk).values().get(), original_user)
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
