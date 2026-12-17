from unittest.mock import Mock, patch
from django.test import Client, TestCase
from django.utils import timezone
from flota.access import session_fingerprint
from flota.models import AppUser
from cloud.models import AdminGrant
from cloud.test_admin_recovery import restore_santiago_admin

ELECTRON = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 futuro-construcciones/2.1.0 Chrome/130.0 Electron/33.0 Safari/537.36'


class GoogleDesdeAppTests(TestCase):
    """Google no deja iniciar sesión dentro de la app: se verifica en el navegador y vuelve a la app."""

    def setUp(self):
        self.owner = restore_santiago_admin()
        self.app = Client(HTTP_USER_AGENT=ELECTRON)
        session = self.app.session
        session.update({'app_user_id': self.owner.pk, 'app_auth_hash': session_fingerprint(self.owner)})
        session.save()
        self.browser = Client()

    def claims(self, flow, sub='owner-sub'):
        return {'nonce': flow['nonce'], 'email_verified': True, 'email': 'owner@example.com',
                'sub': sub, 'iat': timezone.now().timestamp()}

    def start(self):
        response = self.app.get('/oauth/google/iniciar/', {'next': '/usuarios/'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'cloud/google_app.html')
        self.assertContains(response, 'https://accounts.google.com/o/oauth2/v2/auth?')
        return self.app.session['oauth_flow']

    def callback(self, flow, sub='owner-sub'):
        token = Mock()
        token.json.return_value = {'id_token': 'test-only'}
        with patch('cloud.views.requests.post', return_value=token), \
                patch('cloud.views.verify_oauth2_token', return_value=self.claims(flow, sub)):
            return self.browser.get('/api/auth/google/callback', {'state': flow['state'], 'code': 'test-only'})

    def test_la_app_abre_google_afuera_y_toma_la_verificacion_del_navegador(self):
        flow = self.start()
        self.assertTrue(flow['handoff'])
        self.assertFalse(self.app.get('/api/auth/google/estado').json()['verificado'])
        response = self.callback(flow)
        self.assertContains(response, 'Autorizar la app')
        self.assertContains(response, self.owner.name)
        self.assertFalse(AdminGrant.objects.exists())  # nada sin confirmar en el navegador
        token = response.context['confirm_token']
        # El navegador no tiene sesión en la web: cualquier otro pedido suyo la vacía (pasó con el ícono).
        self.browser.get('/favicon.ico')
        response = self.browser.post('/oauth/google/confirmar/', {'confirmacion': token})
        self.assertContains(response, 'La app ya está verificada')
        grant = AdminGrant.objects.get()
        # La verificación dura 10 minutos.
        self.assertAlmostEqual((grant.expires_at - timezone.now()).total_seconds(), 600, delta=30)
        self.assertEqual(grant.session_key, self.app.session.session_key)
        self.assertEqual(grant.user, self.owner)
        self.assertTrue(self.app.get('/api/auth/google/estado').json()['verificado'])
        self.assertEqual(self.app.session['admin_grant'], str(grant.pk))
        self.assertContains(self.app.get('/usuarios/'), 'Verificado con Google')
        # El navegador no queda con sesión en la app.
        self.assertNotIn('app_user_id', self.browser.session)

    def test_otra_cuenta_de_google_no_autoriza(self):
        response = self.callback(self.start(), sub='otra-cuenta')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.browser.post('/oauth/google/confirmar/').status_code, 403)
        self.assertEqual(self.browser.post('/oauth/google/confirmar/', {'confirmacion': 'inventada'}).status_code, 403)
        self.assertFalse(AdminGrant.objects.exists())

    def test_el_enlace_de_google_sirve_una_sola_vez(self):
        flow = self.start()
        self.assertEqual(self.callback(flow).status_code, 200)
        self.assertEqual(Client().get('/api/auth/google/callback', {'state': flow['state'], 'code': 'x'}).status_code, 403)

    def test_sin_sesion_en_la_app_no_arranca(self):
        response = Client(HTTP_USER_AGENT=ELECTRON).get('/oauth/google/iniciar/')
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'Primero ingresá a la app', status_code=403)

    def test_si_cambia_la_clave_de_la_app_no_autoriza(self):
        flow = self.start()
        import uuid
        self.owner.session_version = uuid.uuid4()
        self.owner.save()
        self.assertEqual(self.callback(flow).status_code, 403)
        self.assertFalse(AdminGrant.objects.exists())

    def test_state_inventado_no_toca_otra_sesion(self):
        self.start()
        response = self.browser.get('/api/auth/google/callback', {'state': 'inventado', 'code': 'x'})
        self.assertEqual(response.status_code, 403)
        self.assertIn('oauth_flow', self.app.session)

    def test_navegador_normal_sigue_yendo_directo_a_google(self):
        browser = Client()
        session = browser.session
        session.update({'app_user_id': self.owner.pk, 'app_auth_hash': session_fingerprint(self.owner)})
        session.save()
        response = browser.get('/oauth/google/iniciar/', {'next': '/usuarios/'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('https://accounts.google.com/'))
