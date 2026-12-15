import json
import os
from unittest.mock import patch

from django.test import Client, TestCase

from flota.models import AppUser
from .models import Provision


class PushCloudTests(TestCase):
    """En la web publicada: la revisión periódica entra con su clave; los equipos sólo con sesión."""

    @classmethod
    def setUpTestData(cls):
        user = AppUser.objects.get(name='Garita')
        user.set_password('Test-only-secret-2847')
        user.active = user.requires_password = True
        user.permissions = ['departures.view', 'departures.create', 'returns.view', 'returns.close']
        user.save()
        Provision.objects.create(pk=1)

    def test_periodic_check_is_reachable_only_with_its_token(self):
        client = Client()
        with patch.dict(os.environ, {'NOTIFY_CRON_TOKEN': 'k' * 40}):
            self.assertEqual(client.post('/api/notificaciones/revisar').status_code, 401)
            response = client.post('/api/notificaciones/revisar', HTTP_AUTHORIZATION='Bearer ' + 'k' * 40)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'afuera': 0, 'fichador': 0})

    def test_device_api_needs_session(self):
        client = Client()
        for name in ('estado', 'guardar', 'quitar', 'probar'):
            response = client.post(f'/api/notificaciones/equipo/{name}', '{}', content_type='application/json')
            self.assertEqual(response.status_code, 401, name)

    def test_logged_user_sees_the_settings_page(self):
        client = Client(enforce_csrf_checks=True)
        token = client.get('/api/auth/csrf').json()['csrfToken']
        client.post('/api/auth/login', json.dumps({'username': 'garita', 'password': 'Test-only-secret-2847'}),
                    content_type='application/json', HTTP_X_CSRFTOKEN=token)
        page = client.get('/mi-usuario/notificaciones/telefono/')
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn('Cada salida y entrada', html)
        self.assertNotIn('Avisos de administración', html)
