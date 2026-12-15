import json
import os
from unittest.mock import patch

from django.test import Client, TestCase, override_settings

from flota.models import AppUser
from .models import Provision


@override_settings(SECRET_KEY='prueba-' * 8)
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

    def test_without_env_token_only_the_database_can_authorize(self):
        with patch.dict(os.environ, {'NOTIFY_CRON_TOKEN': ''}):
            response = Client().post('/api/notificaciones/revisar', HTTP_AUTHORIZATION='Bearer ' + 'k' * 40)
        self.assertEqual(response.status_code, 401)

    def test_keys_are_derived_from_the_secret_key(self):
        from flota import push
        with patch.dict(os.environ, {'VAPID_PUBLIC_KEY': '', 'VAPID_PRIVATE_KEY': ''}):
            self.assertTrue(push.enabled())
            key = push.public_key()
            self.assertEqual(len(push.unb64u(key)), 65)
            self.assertEqual(key, push.public_key())
            self.assertTrue(push.vapid_authorization('https://fcm.googleapis.com/fcm/send/x').startswith('vapid t='))

    def test_device_api_needs_session(self):
        client = Client()
        for name in ('estado', 'guardar', 'quitar', 'probar'):
            response = client.post(f'/api/notificaciones/equipo/{name}', '{}', content_type='application/json')
            self.assertEqual(response.status_code, 401, name)

    @patch.dict(os.environ, {'VAPID_PUBLIC_KEY': '', 'VAPID_PRIVATE_KEY': ''})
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
        self.assertNotIn('data-public-key=""', html)
