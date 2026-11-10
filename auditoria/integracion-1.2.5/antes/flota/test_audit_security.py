"""Regresiones de auditoría: fixtures sintéticos y proveedores externos simulados."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import Client, RequestFactory, TestCase

from . import test_isolation  # noqa: F401
from . import views
from .middleware import DatabaseSafetyMiddleware


class AuditSecurityTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = SimpleNamespace(pk=98765, permissions=[], can_manage_all=False)
        self.payload = {'area': 'attendance', 'date_from': '2026-10-01',
                        'date_to': '2026-10-18', 'messages': [{'role': 'user', 'content': 'Auditoría sintética'}]}








    @patch('flota.middleware.create_automatic_backup')
    def test_anonymous_post_does_not_copy_database(self, backup):
        request = self.factory.post('/vehiculos/nuevo/')
        request.session = {}
        middleware = DatabaseSafetyMiddleware(lambda req: None)
        with patch.object(settings, 'DATABASES', {'default': {'NAME': 'synthetic.db'}}):
            middleware.process_view(request, views.vehicle_create, (), {})
        backup.assert_not_called()

    @patch('flota.middleware.create_automatic_backup')
    def test_denied_action_does_not_copy_database(self, backup):
        request = self.factory.post('/vehiculos/nuevo/')
        request.app_user = self.user
        middleware = DatabaseSafetyMiddleware(lambda req: None)
        with patch.object(settings, 'DATABASES', {'default': {'NAME': 'synthetic.db'}}):
            middleware.process_view(request, views.vehicle_create, (), {})
        backup.assert_not_called()

    @patch('flota.middleware.create_automatic_backup')
    def test_csrf_rejection_precedes_backup(self, backup):
        with patch.object(settings, 'DATABASES', {'default': {'NAME': 'synthetic.db'}}):
            response = Client(enforce_csrf_checks=True).post('/vehiculos/nuevo/', {})
        self.assertEqual(response.status_code, 403)
        backup.assert_not_called()

    @patch('flota.services.operational_reset.clear_all_managed_data')
    @patch('flota.services.database_safety.create_backup')
    def test_export_permission_does_not_allow_data_reset(self, backup, reset):
        request = self.factory.post('/configuracion/exportar-base/',
                                    {'action': 'clear_all', 'confirmation': 'BORRAR TODO'})
        request.app_user = SimpleNamespace(pk=98765, permissions=['backup.export'], can_manage_all=False)
        # Messages are irrelevant: observe authorization before the operation.
        with patch('flota.views.messages.success'):
            response = views.database_export(request)
        self.assertEqual(response.status_code, 403)
        backup.assert_not_called()
        reset.assert_not_called()
