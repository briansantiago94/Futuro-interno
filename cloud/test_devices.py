"""Equipos de confianza: la PC de Garita entra sola, y en ningún otro lado se saltea la contraseña."""
import json
from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone

from flota.access import session_fingerprint
from flota.models import AppUser

from .devices import COOKIE, PAUSE_COOKIE
from .models import AdminAudit, AdminGrant, Provision, TrustedDevice


class TrustedDeviceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Provision.objects.create(pk=1)
        cls.admin = AppUser.objects.create(name='Jefe', role=AppUser.ROLE_ADMIN, requires_password=True, active=True)
        cls.admin.set_password('Admin-test-secret-2847')
        cls.admin.save()
        cls.garita = AppUser.objects.get(name='Garita')
        cls.garita.set_password('Garita-test-secret-2847')
        cls.garita.active = cls.garita.requires_password = True
        cls.garita.must_change_password = False
        cls.garita.role = AppUser.ROLE_OPERATOR
        cls.garita.permissions = None
        cls.garita.save()

    def login(self, client, name, password):
        token = client.get('/api/auth/csrf').json()['csrfToken']
        return client.post('/api/auth/login', json.dumps({'username': name, 'password': password}),
                           content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def admin_client(self, verified=True):
        client = Client()
        self.assertEqual(self.login(client, 'Jefe', 'Admin-test-secret-2847').status_code, 200)
        if verified:
            grant = AdminGrant.objects.create(
                user=self.admin, session_key=client.session.session_key, fingerprint=session_fingerprint(self.admin),
                action='/api/admin/users', expires_at=timezone.now() + timedelta(minutes=5), google_subject='owner-sub')
            session = client.session
            session['admin_grant'] = str(grant.pk)
            session.save()
        return client

    def trust(self, client, user=None):
        return client.post(f'/cloud/usuarios/{(user or self.garita).pk}/confiar-equipo/', {'name': 'PC Garita'})

    def device_client(self):
        response = self.trust(self.admin_client())
        client = Client()
        client.cookies[COOKIE] = response.cookies[COOKIE].value
        return client

    def logged_user(self, client):
        response = client.get('/api/auth/session')
        return response.json()['user']['name'] if response.status_code == 200 else None

    def test_verified_admin_trusts_the_pc_and_it_stays_as_garita(self):
        admin = self.admin_client()
        response = self.trust(admin)
        self.assertEqual(response.status_code, 302)
        cookie = response.cookies[COOKIE]
        self.assertTrue(cookie['httponly'])
        self.assertGreater(int(cookie['max-age']), 300 * 24 * 3600)
        device = TrustedDevice.objects.get()
        self.assertNotEqual(device.token_hash, cookie.value)  # en la base sólo queda la huella
        self.assertEqual(self.logged_user(admin), 'Garita')  # el administrador salió
        self.assertTrue(AdminAudit.objects.filter(target_id=self.garita.pk).exists())

    def test_trusted_pc_enters_without_password_after_closing_the_app(self):
        client = self.device_client()
        page = client.get('/salidas/nueva/')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self.logged_user(client), 'Garita')
        self.assertEqual(client.get('/ingresar/').status_code, 302)

    def test_needs_google_verification(self):
        response = self.trust(self.admin_client(verified=False))
        self.assertFalse(TrustedDevice.objects.exists())
        self.assertNotIn(COOKIE, response.cookies)

    def test_garita_cannot_trust_its_own_pc(self):
        client = Client()
        self.login(client, 'Garita', 'Garita-test-secret-2847')
        self.trust(client)
        self.assertFalse(TrustedDevice.objects.exists())

    def test_admin_accounts_cannot_be_trusted(self):
        self.trust(self.admin_client(), user=self.admin)
        self.assertFalse(TrustedDevice.objects.exists())

    def test_other_devices_still_need_the_password(self):
        self.device_client()
        stranger = Client()
        self.assertEqual(stranger.get('/').status_code, 302)
        stranger.cookies[COOKIE] = 'llave-inventada'
        self.assertEqual(stranger.get('/').status_code, 302)
        self.assertIsNone(self.logged_user(stranger))

    def test_change_user_pauses_until_the_app_is_closed(self):
        client = self.device_client()
        client.get('/')
        logout = client.get('/salir/')
        self.assertIn(PAUSE_COOKIE, logout.cookies)
        page = client.get('/ingresar/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Entrar como Garita')
        self.assertEqual(client.get('/').status_code, 302)
        # El botón de la pantalla de ingreso vuelve a Garita.
        token = client.get('/api/auth/csrf').json()['csrfToken']
        client.post('/ingresar/equipo/', {'csrfmiddlewaretoken': token})
        self.assertEqual(self.logged_user(client), 'Garita')

    def test_revoked_or_deactivated_stops_working(self):
        client = self.device_client()
        TrustedDevice.objects.update(revoked_at=timezone.now())
        client.get('/salir/')
        client.cookies.pop(PAUSE_COOKIE, None)
        self.assertEqual(client.get('/').status_code, 302)
        TrustedDevice.objects.update(revoked_at=None)
        AppUser.objects.filter(pk=self.garita.pk).update(active=False)
        self.assertEqual(client.get('/').status_code, 302)

    def test_password_change_keeps_the_trusted_pc_working(self):
        client = self.device_client()
        garita = AppUser.objects.get(pk=self.garita.pk)
        garita.set_password('Otra-clave-test-9911')
        garita.save()
        self.assertEqual(client.get('/salidas/nueva/').status_code, 200)
        self.assertEqual(self.logged_user(client), 'Garita')

    def test_user_form_offers_it_only_for_common_users(self):
        admin = self.admin_client()
        page = admin.get(f'/usuarios/{self.garita.pk}/editar/').content.decode()
        self.assertIn('Confiar en este equipo', page)
        self.assertIn(f'/cloud/usuarios/{self.garita.pk}/confiar-equipo/', page)
        admin_page = admin.get(f'/usuarios/{self.admin.pk}/editar/').content.decode()
        self.assertNotIn('confiar-equipo', admin_page)
        self.assertIn('Los administradores siempre ingresan con contraseña', admin_page)
