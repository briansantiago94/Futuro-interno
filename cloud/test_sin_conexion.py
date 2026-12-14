import json

from django.test import Client, TestCase

from flota.models import AppUser
from .models import Provision


class OfflineShellCloudTests(TestCase):
    """En la web publicada, la pantalla sin conexión y el service worker no piden sesión, pero los datos sí."""

    @classmethod
    def setUpTestData(cls):
        user = AppUser.objects.get(name='Garita')
        user.set_password('Test-only-secret-2847')
        user.active = user.requires_password = True
        user.permissions = ['departures.view', 'departures.create', 'returns.view', 'returns.close']
        user.save()
        Provision.objects.create(pk=1)

    def test_shell_and_worker_are_public(self):
        client = Client()
        self.assertEqual(client.get('/sin-conexion/').status_code, 200)
        worker = client.get('/sw.js')
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(worker['Service-Worker-Allowed'], '/')

    def test_data_and_submissions_need_session(self):
        client = Client()
        self.assertEqual(client.get('/api/porteria/sin-conexion/datos').status_code, 401)
        self.assertEqual(client.post('/api/porteria/sin-conexion/enviar', '{}', content_type='application/json',
                                    ).status_code, 401)

    def test_logged_user_gets_snapshot(self):
        client = Client(enforce_csrf_checks=True)
        token = client.get('/api/auth/csrf').json()['csrfToken']
        client.post('/api/auth/login', json.dumps({'username': 'garita', 'password': 'Test-only-secret-2847'}),
                    content_type='application/json', HTTP_X_CSRFTOKEN=token)
        response = client.get('/api/porteria/sin-conexion/datos')
        data = response.json()
        self.assertIn('user', data, data)
        self.assertTrue(data['user']['can_depart'])
        self.assertTrue(data['csrf'])
