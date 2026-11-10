"""Observaciones reproducibles de riesgos pendientes; solo datos sintéticos."""
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.conf import settings
from django.test import TestCase, Client, SimpleTestCase
from flota import test_isolation
from flota.models import AppUser
from flota.models import AccessEntry, Vehicle, Movement
from flota.reports import period_report, month_period
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from flota.forms import AppUserCreateForm
from flota.services.database_safety import replace_database

class PendingAuthObservations(TestCase):
    def setUp(self):
        self.user = AppUser.objects.create(name='Synthetic audit account', role='admin')
        self.user.set_password('Synthetic-audit-only-4837')
        self.user.save()

    def login(self):
        self.assertEqual(self.client.post('/ingresar/', {'user_id': self.user.pk,
                         'password': 'Synthetic-audit-only-4837'}).status_code, 302)

    def test_old_session_survives_password_change(self):
        self.login()
        self.user.set_password('Replacement-synthetic-only-4837')
        self.user.save()
        self.assertEqual(self.client.get('/usuarios/').status_code, 200)

    def test_issued_cookie_survives_logout(self):
        self.login()
        issued_cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.client.get('/salir/')
        second_client = Client()
        second_client.cookies[settings.SESSION_COOKIE_NAME] = issued_cookie
        self.assertEqual(second_client.get('/usuarios/').status_code, 200)

    def test_passwordless_admin_can_login(self):
        self.user.requires_password = False
        self.user.save()
        self.assertEqual(self.client.post('/ingresar/', {'user_id': self.user.pk}).status_code, 302)
        self.assertEqual(self.client.get('/usuarios/').status_code, 200)

    def test_public_login_enumerates_synthetic_account(self):
        response = self.client.get('/ingresar/')
        self.assertContains(response, self.user.name)

    def test_four_character_password_is_accepted(self):
        form = AppUserCreateForm(data={'name': 'Synthetic new account', 'role': 'operator',
            'requires_password': True, 'active': True, 'password': '4826', 'confirm_password': '4826'})
        self.assertTrue(form.is_valid(), form.errors)

class PendingRestoreObservation(SimpleTestCase):
    def test_unrelated_valid_sqlite_can_replace_database(self):
        with tempfile.TemporaryDirectory(prefix='futuro-restore-audit-') as folder:
            root = Path(folder)
            current, incoming = root/'current.db', root/'incoming.db'
            for path, table in [(current, 'synthetic_original'), (incoming, 'unrelated')]:
                with closing(sqlite3.connect(path)) as db:
                    db.execute(f'CREATE TABLE {table} (value TEXT)')
                    db.commit()
            with patch('flota.services.database_safety.database_path', return_value=current), \
                 patch('flota.services.database_safety.backups_dir', return_value=root/'backups'), \
                 patch('flota.services.database_safety.connections.close_all'):
                (root/'backups').mkdir()
                replace_database(incoming, 'synthetic-audit')
            with closing(sqlite3.connect(current)) as db:
                self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [('unrelated',)])


class PendingBehaviorObservations(TestCase):
    def test_returns_permission_exposes_external_access(self):
        user = AppUser.objects.create(name='Synthetic return operator', role='operator',
                                     requires_password=False, permissions=['returns.view'])
        AccessEntry.objects.create(driver_name='Synthetic external visitor', vehicle_text='AUDIT', notes='Synthetic private note')
        self.client.post('/ingresar/', {'user_id': user.pk})
        self.assertContains(self.client.get('/entradas/'), 'Synthetic private note')
        self.assertEqual(self.client.get('/accesos/').status_code, 403)

    def test_report_queries_grow_per_vehicle(self):
        now = timezone.now()
        start, end = month_period(now.year, now.month)
        def add_vehicle(index):
            vehicle = Vehicle.objects.create(name=f'Synthetic audit vehicle {index}', tracks_mileage=False)
            Movement.objects.create(vehicle=vehicle, driver_name='Synthetic driver', departure_at=now)
        add_vehicle(1)
        with CaptureQueriesContext(connection) as first:
            period_report(start, end)
        for index in range(2, 21):
            add_vehicle(index)
        with CaptureQueriesContext(connection) as second:
            period_report(start, end)
        print(f'SYNTHETIC_REPORT_QUERIES vehicles=1 queries={len(first)}; vehicles=20 queries={len(second)}')
        self.assertGreaterEqual(len(second) - len(first), 19)
