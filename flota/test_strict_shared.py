import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings

from . import test_isolation  # noqa
from .models import AppUser, Vehicle
from .services.shared_revision import install_revision_tracking, revision, token


@override_settings(DESKTOP_POLICY=True)
class StrictSharedTests(TransactionTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(APP_STORAGE_DIR=Path(self.temp.name))
        self.override.enable()
        self.addCleanup(self.override.disable)
        install_revision_tracking(connection)
        self.admin = AppUser.objects.create(name='Prueba estricta', role='admin', requires_password=False)
        self.client.post('/ingresar/', {'user_id': self.admin.pk, '_futuro_revision': token(revision(connection))})

    def test_stale_submission_is_rejected_before_business_write(self):
        vehicle = Vehicle.objects.create(name='Prueba', active=True)
        old = token(revision(connection))
        Vehicle.objects.filter(pk=vehicle.pk).update(name='Cambio externo')
        response = self.client.post(f'/vehiculos/{vehicle.pk}/activar/', {'_futuro_revision': old})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response['X-Futuro-Stale'], '1')
        vehicle.refresh_from_db()
        self.assertTrue(vehicle.active)

    def test_committed_change_schedules_backup_but_rollback_does_not(self):
        vehicle = Vehicle.objects.create(name='Prueba', active=True)
        with patch('flota.services.backup_policy.queue') as queue:
            response = self.client.post(f'/vehiculos/{vehicle.pk}/activar/', {'_futuro_revision': token(revision(connection))})
            self.assertEqual(response.status_code, 302)
            queue.schedule.assert_called_once_with()
            queue.reset_mock()
            before = revision(connection)
            try:
                with transaction.atomic():
                    Vehicle.objects.filter(pk=vehicle.pk).update(name='No guardar')
                    transaction.on_commit(queue.schedule)
                    raise ValueError('rollback deliberado')
            except ValueError:
                pass
            self.assertEqual(revision(connection), before)
            queue.schedule.assert_not_called()

    def test_html_forms_receive_revision_tokens_and_emergency_panel_has_no_manual_backup(self):
        page = self.client.get('/vehiculos/nuevo/').content.decode()
        self.assertIn('name="_futuro_revision"', page)
        self.assertIn('name="futuro-revision"', page)
        panel = self.client.get('/configuracion/exportar-base/').content.decode()
        self.assertIn('Restauración de Emergencia', panel)
        self.assertNotIn('Crear respaldo', panel)
        self.assertNotIn('Borrar todo', panel)
