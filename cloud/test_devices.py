"""Equipos: registro de dónde se abrió la web y equipos de confianza atados al hardware."""
import hashlib
import json
from datetime import timedelta

from django.test import Client, TestCase
from django.utils import timezone

from flota.access import session_fingerprint
from flota.models import AppUser

from .devices import COOKIE, PAUSE_COOKIE
from .models import AdminAudit, AdminGrant, Device, Provision

HWID = hashlib.sha256(b'futuro-equipo:pc-de-garita').hexdigest()
OTHER_HWID = hashlib.sha256(b'futuro-equipo:otra-pc').hexdigest()


class DeviceTests(TestCase):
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

    def garita_pc(self, hwid=HWID):
        """La app de escritorio de la garita: entra una vez con contraseña y queda registrada."""
        client = Client(HTTP_X_FUTURO_EQUIPO=hwid, HTTP_USER_AGENT='Mozilla/5.0 (Windows NT 10.0) FuturoConstrucciones/2.1.0 Electron')
        self.login(client, 'Garita', 'Garita-test-secret-2847')
        client.get('/salidas/nueva/')
        return client

    def admin_client(self, verified=True):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 (iPhone)')
        self.login(client, 'Jefe', 'Admin-test-secret-2847')
        if verified:
            grant = AdminGrant.objects.create(
                user=self.admin, session_key=client.session.session_key, fingerprint=session_fingerprint(self.admin),
                action='/api/admin/users', expires_at=timezone.now() + timedelta(minutes=5), google_subject='owner-sub')
            session = client.session
            session['admin_grant'] = str(grant.pk)
            session.save()
        return client

    def trust(self, client, devices, user=None):
        return client.post(f'/cloud/usuarios/{(user or self.garita).pk}/equipos/', {'devices': [d.pk for d in devices]})

    def fresh(self, client):
        """Misma PC después de cerrar la app: sin sesión, con la llave guardada."""
        again = Client(**{k: v for k, v in client.defaults.items()})
        again.cookies[COOKIE] = client.cookies[COOKIE].value
        return again

    def logged_user(self, client):
        response = client.get('/api/auth/session')
        return response.json()['user']['name'] if response.status_code == 200 else None

    def test_devices_are_registered_with_hardware_number(self):
        pc = self.garita_pc()
        device = Device.objects.get()
        self.assertEqual(device.kind, Device.KIND_APP)
        self.assertEqual(device.platform, 'Windows')
        self.assertEqual(device.last_user, self.garita)
        self.assertNotEqual(device.hwid_hash, HWID)  # sólo una huella del número
        self.assertNotEqual(device.token_hash, pc.cookies[COOKIE].value)  # sólo una huella de la llave
        self.assertTrue(pc.cookies[COOKIE]['httponly'])

    def test_admin_picks_devices_from_the_list_and_the_pc_enters_alone(self):
        pc = self.garita_pc()
        admin = self.admin_client()
        page = admin.get(f'/usuarios/{self.garita.pk}/editar/').content.decode()
        device = Device.objects.get(kind=Device.KIND_APP)
        self.assertIn(device.code, page)
        self.assertIn('App de escritorio', page)
        self.trust(admin, [device])
        device.refresh_from_db()
        self.assertEqual(device.trusted_user, self.garita)
        self.assertTrue(AdminAudit.objects.filter(target_id=self.garita.pk).exists())
        reopened = self.fresh(pc)
        self.assertEqual(reopened.get('/salidas/nueva/').status_code, 200)
        self.assertEqual(self.logged_user(reopened), 'Garita')

    def test_several_devices_and_unchecking_removes_them(self):
        pc1 = self.garita_pc()
        pc2 = self.garita_pc(OTHER_HWID)
        admin = self.admin_client()
        devices = list(Device.objects.filter(kind=Device.KIND_APP))
        self.trust(admin, devices)
        self.assertEqual(Device.objects.filter(trusted_user=self.garita).count(), 2)
        self.trust(admin, devices[:1])
        self.assertEqual(Device.objects.filter(trusted_user=self.garita).count(), 1)
        self.assertIsNotNone(pc1) and self.assertIsNotNone(pc2)

    def test_copied_key_on_another_pc_does_not_enter(self):
        pc = self.garita_pc()
        self.trust(self.admin_client(), [Device.objects.get(kind=Device.KIND_APP)])
        thief = Client(HTTP_X_FUTURO_EQUIPO=OTHER_HWID)
        thief.cookies[COOKIE] = pc.cookies[COOKIE].value
        self.assertEqual(thief.get('/salidas/nueva/').status_code, 302)
        no_number = Client()
        no_number.cookies[COOKIE] = pc.cookies[COOKIE].value
        self.assertEqual(no_number.get('/salidas/nueva/').status_code, 302)
        self.assertIsNone(self.logged_user(no_number))

    def test_needs_google_verification_and_a_common_user(self):
        self.garita_pc()
        device = Device.objects.get(kind=Device.KIND_APP)
        self.trust(self.admin_client(verified=False), [device])
        self.assertFalse(Device.objects.filter(trusted_user__isnull=False).exists())
        self.trust(self.admin_client(), [device], user=self.admin)
        self.assertFalse(Device.objects.filter(trusted_user__isnull=False).exists())

    def test_garita_cannot_trust_its_own_pc(self):
        pc = self.garita_pc()
        pc.post(f'/cloud/usuarios/{self.garita.pk}/equipos/', {'devices': [Device.objects.get().pk]})
        self.assertFalse(Device.objects.filter(trusted_user__isnull=False).exists())

    def test_change_user_pauses_until_the_app_is_closed(self):
        pc = self.garita_pc()
        self.trust(self.admin_client(), [Device.objects.get(kind=Device.KIND_APP)])
        logout = pc.get('/salir/')
        self.assertIn(PAUSE_COOKIE, logout.cookies)
        page = pc.get('/ingresar/')
        self.assertContains(page, 'Entrar como Garita')
        self.assertEqual(pc.get('/salidas/nueva/').status_code, 302)
        token = pc.get('/api/auth/csrf').json()['csrfToken']
        pc.post('/ingresar/equipo/', {'csrfmiddlewaretoken': token})
        self.assertEqual(self.logged_user(pc), 'Garita')

    def test_deactivated_user_or_untrusted_stops_working(self):
        pc = self.garita_pc()
        admin = self.admin_client()
        device = Device.objects.get(kind=Device.KIND_APP)
        self.trust(admin, [device])
        AppUser.objects.filter(pk=self.garita.pk).update(active=False)
        self.assertEqual(self.fresh(pc).get('/salidas/nueva/').status_code, 302)
        AppUser.objects.filter(pk=self.garita.pk).update(active=True)
        self.trust(admin, [])
        self.assertEqual(self.fresh(pc).get('/salidas/nueva/').status_code, 302)

    def test_password_change_keeps_the_trusted_pc_working(self):
        pc = self.garita_pc()
        self.trust(self.admin_client(), [Device.objects.get(kind=Device.KIND_APP)])
        garita = AppUser.objects.get(pk=self.garita.pk)
        garita.set_password('Otra-clave-test-9911')
        garita.save()
        reopened = self.fresh(pc)
        self.assertEqual(reopened.get('/salidas/nueva/').status_code, 200)

    def test_user_menu_shows_this_device_number(self):
        pc = self.garita_pc()
        page = pc.get('/salidas/nueva/').content.decode()
        self.assertIn(f'Este equipo: {Device.objects.get().code}', page)

    def test_admin_accounts_never_offer_trusted_devices(self):
        admin = self.admin_client()
        page = admin.get(f'/usuarios/{self.admin.pk}/editar/').content.decode()
        self.assertNotIn('Guardar equipos de confianza', page)
        self.assertIn('Los administradores siempre ingresan con contraseña', page)


FP = hashlib.sha256(b'gpu-intel|8 nucleos|1920x1080').hexdigest()
OTHER_FP = hashlib.sha256(b'gpu-nvidia|16 nucleos|2560x1440').hexdigest()


class BrowserDeviceTests(DeviceTests):
    """La web en un navegador: atada a la huella del equipo calculada en el momento."""

    def browser(self, fp=FP):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 (Windows NT 10.0) Chrome/140')
        client.cookies['futuro_huella'] = fp
        self.login(client, 'Garita', 'Garita-test-secret-2847')
        client.get('/salidas/nueva/')
        return client

    def reopen(self, client):
        again = Client(HTTP_USER_AGENT='Mozilla/5.0 (Windows NT 10.0) Chrome/140')
        again.cookies[COOKIE] = client.cookies[COOKIE].value
        again.cookies['futuro_huella'] = client.cookies['futuro_huella'].value
        return again

    def enter(self, client, live_fp):
        token = client.get('/api/auth/csrf').json()['csrfToken']
        return client.post('/ingresar/equipo/', {'csrfmiddlewaretoken': token, 'huella': live_fp})

    def test_browser_registers_its_fingerprint(self):
        self.browser()
        device = Device.objects.get()
        self.assertEqual(device.kind, Device.KIND_BROWSER)
        self.assertTrue(device.fp_hash)
        self.assertNotEqual(device.fp_hash, FP)

    def test_trusted_browser_enters_with_live_fingerprint(self):
        browser = self.browser()
        self.trust(self.admin_client(), [Device.objects.get(kind=Device.KIND_BROWSER)])
        reopened = self.reopen(browser)
        self.assertEqual(reopened.get('/salidas/nueva/').status_code, 302)  # sin huella en vivo no entra solo
        page = reopened.get('/ingresar/')
        self.assertContains(page, 'data-device-auto')
        self.assertContains(page, 'Entrando como Garita')
        self.assertEqual(self.enter(reopened, FP)['Location'], '/')
        self.assertEqual(self.logged_user(reopened), 'Garita')

    def test_stolen_cookies_on_another_computer_do_not_enter(self):
        browser = self.browser()
        self.trust(self.admin_client(), [Device.objects.get(kind=Device.KIND_BROWSER)])
        thief = self.reopen(browser)  # se lleva hasta la cookie con la huella guardada
        response = self.enter(thief, OTHER_FP)  # pero la huella en vivo es la de su PC
        self.assertEqual(response['Location'], '/ingresar/?equipo=no')
        self.assertIsNone(self.logged_user(thief))
        page = thief.get('/ingresar/?equipo=no')
        self.assertNotContains(page, 'data-device-auto')

    def test_devices_without_hardware_binding_cannot_be_trusted(self):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 (Windows NT 10.0) Chrome/140')
        self.login(client, 'Garita', 'Garita-test-secret-2847')
        client.get('/salidas/nueva/')
        device = Device.objects.get()
        self.assertFalse(device.bound)
        self.trust(self.admin_client(), [device])
        self.assertFalse(Device.objects.filter(trusted_user__isnull=False).exists())
