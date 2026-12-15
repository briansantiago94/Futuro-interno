import json
import os
from datetime import timedelta
from unittest.mock import patch, Mock
from django.test import TestCase, Client, override_settings
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from flota.models import AppUser
from flota.access import session_fingerprint
from .models import Provision, AdminGrant, AdminAudit, Configuration
from .security import admin_action


class CloudAuthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = AppUser.objects.get(name='Garita')
        cls.user.set_password('Test-only-secret-2847')
        cls.user.active = cls.user.requires_password = True
        cls.user.permissions = ['users.manage', 'departures.view', 'accesses.view']
        cls.user.save()
        Provision.objects.create(pk=1)

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def token(self, client=None):
        return (client or self.client).get('/api/auth/csrf').json()['csrfToken']

    def login(self, client=None):
        client = client or self.client
        return client.post('/api/auth/login', json.dumps({'username':'garita', 'password':'Test-only-secret-2847'}),
            content_type='application/json', HTTP_X_CSRFTOKEN=self.token(client))

    def post(self, path, data):
        return self.client.post(path, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=self.token())

    def grant(self, action='/api/admin/users'):
        self.login()
        row = AdminGrant.objects.create(user=self.user, session_key=self.client.session.session_key,
            fingerprint=session_fingerprint(self.user), action=action, expires_at=timezone.now()+timedelta(minutes=3), google_subject='owner-sub')
        session = self.client.session
        session['admin_grant'] = str(row.pk)
        session.save()
        return row

    def new_user_data(self):
        return {'name':'Nuevo', 'password':'Another-test-secret-2847', 'permissions':['departures.view'], 'active':True}

    def test_login_and_session_survive_another_client_instance(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.cookies['sessionid']['httponly'])
        second = Client()
        second.cookies = self.client.cookies.copy()
        self.assertEqual(second.get('/api/auth/session').json()['user']['name'], 'Garita')
        self.assertEqual(second.get('/').status_code, 200)

    def test_login_requires_csrf(self):
        self.assertEqual(self.client.post('/api/auth/login', {'username':'Garita'}).status_code, 403)

    def test_login_page_lists_profiles_without_writing_or_leaking_hashes(self):
        from django.contrib.auth.hashers import make_password
        kevin = AppUser.objects.get(name='Kevin')
        AppUser.objects.filter(pk=kevin.pk).update(active=True, requires_password=True,
                                                   password_hash=make_password('1573'), must_change_password=True)
        with patch('cloud.views.restore_owner_admin') as restore:
            response = self.client.get('/ingresar/')
        self.assertContains(response, 'Ingresar como Garita')
        # La contraseña inicial pública no abre sesión: tampoco se ofrece el perfil.
        self.assertNotContains(response, 'Ingresar como Kevin')
        self.assertNotContains(response, self.user.password_hash)
        self.assertIn('no-store', response['Cache-Control'])
        restore.assert_not_called()

    def test_login_preserves_username_after_wrong_password(self):
        response = self.client.post('/ingresar/', {'username': 'Garita', 'password': 'wrong',
            'csrfmiddlewaretoken': self.token()})
        self.assertEqual(response.status_code, 401)
        self.assertContains(response, 'value="Garita"', status_code=401)
        self.assertNotContains(response, 'value="wrong"', status_code=401)
        response = self.client.post('/ingresar/', {'username': 'Garita',
            'password': 'Test-only-secret-2847', 'csrfmiddlewaretoken': self.token()})
        self.assertRedirects(response, '/')

    def test_initial_public_password_never_opens_a_web_session(self):
        from django.contrib.auth.hashers import make_password
        kevin = AppUser.objects.get(name='Kevin')
        AppUser.objects.filter(pk=kevin.pk).update(active=True, requires_password=True,
                                                   password_hash=make_password('1573'), must_change_password=True)
        response = self.post('/api/auth/login', {'username': 'Kevin', 'password': '1573'})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('app_user_id', self.client.session)

    def test_imported_missing_photo_does_not_block_authenticated_header(self):
        from requests import HTTPError
        from unittest.mock import PropertyMock
        AppUser.objects.filter(pk=self.user.pk).update(photo='usuarios/garita/missing.jpg')
        self.login()
        with patch('django.db.models.fields.files.FieldFile.url', new_callable=PropertyMock,
                   side_effect=HTTPError('Object not found')):
            response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="avatar small"')

    def test_uninitialized_database_refuses_legacy_seed_passwords(self):
        Provision.objects.all().delete()
        self.assertEqual(self.login().status_code, 503)

    def test_wrong_password_and_unknown_user_generic(self):
        for username in ['Garita', 'inexistente']:
            response=self.post('/api/auth/login', {'username':username, 'password':'wrong'})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()['error'], 'Usuario o contraseña incorrectos.')

    def test_revocation_after_password_change(self):
        self.login()
        self.user.set_password('Changed-test-secret-2847')
        self.user.save()
        self.assertEqual(self.client.get('/api/auth/session').status_code, 401)

    def test_passwordless_account_cannot_login(self):
        self.user.requires_password=False
        self.user.save()
        self.assertEqual(self.login().status_code, 401)

    def test_admin_role_does_not_bypass_google(self):
        self.user.role='admin'; self.user.save()
        self.login()
        self.assertEqual(self.post('/api/admin/users',self.new_user_data()).status_code,403)
        self.assertFalse(AppUser.objects.filter(name='Nuevo').exists())

    def test_grant_allows_multiple_writes(self):
        self.grant()
        self.assertEqual(self.post('/api/admin/users',self.new_user_data()).status_code,200)
        data=self.new_user_data(); data['name']='Otro'
        self.assertEqual(self.post('/api/admin/users',data).status_code,200)
        self.assertEqual(AdminAudit.objects.count(),2)
        self.assertNotEqual(AppUser.objects.get(name='Nuevo').password_hash, data['password'])

    def test_weak_password_says_which_requirement_fails(self):
        self.grant()
        data = self.new_user_data(); data['password'] = '123'
        response = self.post('/api/admin/users', data)
        self.assertEqual(response.status_code, 400)
        self.assertIn('La contraseña no cumple los requisitos:', response.json()['error'])
        self.assertIn('corta', response.json()['error'])

    def test_grant_can_modify_another_target(self):
        self.grant()
        target = AppUser.objects.create(name='Otro perfil', role='operator')
        self.assertEqual(self.post(f'/api/admin/users/{target.pk}',self.new_user_data()).status_code,200)

    def test_expired_grant(self):
        grant=self.grant(); grant.expires_at=timezone.now()-timedelta(seconds=1); grant.save()
        self.assertEqual(self.post('/api/admin/users',self.new_user_data()).status_code,403)

    def test_legacy_user_mutation_and_sqlite_restore_blocked(self):
        self.login()
        self.assertEqual(self.client.post(f'/usuarios/{self.user.pk}/clave/', HTTP_X_CSRFTOKEN=self.token()).status_code,403)
        self.assertEqual(self.client.get('/configuracion/exportar-base/').status_code,403)
        self.assertEqual(self.client.get('/admin/').status_code,404)

    def test_logout_get_and_post_invalidate_session(self):
        self.login()
        self.assertRedirects(self.client.get('/salir/'), '/ingresar/')
        self.assertEqual(self.client.get('/api/auth/session').status_code,401)
        self.login()
        self.assertEqual(self.post('/api/auth/logout',{}).status_code,200)
        self.assertEqual(self.client.get('/api/auth/session').status_code,401)

    def test_invalid_and_external_actions_rejected(self):
        self.login()
        for action in ['https://evil.invalid/api/admin/users','//evil.invalid','/api/admin/users?x=1','/','/admin/']:
            self.assertFalse(admin_action(action))
            self.assertEqual(self.client.get('/api/auth/google/start',{'action':action}).status_code,403)

    def test_google_wrong_state_without_network(self):
        self.login()
        self.client.get('/api/auth/google/start',{'action':'/api/admin/users'})
        with patch('cloud.views.requests.post') as network:
            self.assertEqual(self.client.get('/api/auth/google/callback', {'state':'wrong','code':'x'}).status_code,403)
            network.assert_not_called()

    def oauth_result(self, overrides=None):
        self.login()
        response=self.client.get('/api/auth/google/start',{'action':'/api/admin/users'})
        self.assertEqual(response.status_code,302)
        flow=self.client.session['oauth_flow']
        claims={'nonce':flow['nonce'],'email_verified':True,'email':'owner@example.com',
                'sub':'owner-sub','iat':timezone.now().timestamp()}
        claims.update(overrides or {})
        token=Mock(); token.json.return_value={'id_token':'verified-by-mock'}
        with patch('cloud.views.requests.post', return_value=token), patch('cloud.views.verify_oauth2_token',return_value=claims):
            return self.client.get('/api/auth/google/callback',{'state':flow['state'],'code':'x'})

    def test_google_owner_receives_grant_and_callback_replay_fails(self):
        response=self.oauth_result()
        self.assertEqual(response.status_code,302)
        self.assertEqual(AdminGrant.objects.count(),1)
        self.assertEqual(self.client.get('/api/auth/google/callback',{'state':'x','code':'x'}).status_code,403)

    def test_google_other_account_rejected(self):
        self.assertEqual(self.oauth_result({'email':'other@gmail.com'}).status_code,403)
        self.assertFalse(AdminGrant.objects.exists())

    def test_google_unverified_email_rejected(self):
        self.assertEqual(self.oauth_result({'email_verified':False}).status_code,403)

    def test_google_wrong_nonce_rejected(self):
        self.assertEqual(self.oauth_result({'nonce':'wrong'}).status_code,403)

    def test_google_stale_identity_rejected(self):
        self.assertEqual(self.oauth_result({'iat':0}).status_code,403)

    def test_csrf_applies_to_granted_write(self):
        self.grant()
        self.assertEqual(self.client.post('/api/admin/users',self.new_user_data()).status_code,403)

    def test_login_throttle_is_shared_between_clients(self):
        from .security import allow_login
        for _ in range(10):
            self.assertTrue(allow_login('example','ip-a'))
        self.assertFalse(allow_login('example','ip-b'))

    def test_configuration_persists_outside_filesystem(self):
        from flota.services.paths import update_local_settings, load_local_settings
        with patch('flota.services.paths.settings_file',side_effect=AssertionError('No filesystem config')):
            update_local_settings({'application_name':'Web', 'attendance_schedules':{'morning':{'toleranciaEntrada':15}}})
            self.assertEqual(load_local_settings()['application_name'],'Web')
            from flota.attendance_schedule import schedules
            self.assertEqual(schedules()['morning']['toleranciaEntrada'],15)

    def test_initialization_is_idempotent(self):
        before=AppUser.objects.get(pk=self.user.pk).password_hash
        with patch.dict(os.environ, {'GARITA_PASSWORD_HASH':make_password('different')}):
            call_command('bootstrap_cloud_users',verbosity=0)
        self.assertEqual(AppUser.objects.get(pk=self.user.pk).password_hash,before)

    def test_initialization_rejects_plaintext(self):
        Provision.objects.all().delete()
        AppUser.objects.filter(name='Garita').update(password_hash='')
        with patch.dict(os.environ,{'GARITA_PASSWORD_HASH':'plaintext'}):
            with self.assertRaises(CommandError):
                call_command('bootstrap_cloud_users',verbosity=0)
        self.assertFalse(Provision.objects.exists())

    def test_missing_media_configuration_rejects_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.login()
        response = self.client.post('/mi-usuario/foto/', {'photo':SimpleUploadedFile('test.png', b'example')}, HTTP_X_CSRFTOKEN=self.token())
        self.assertEqual(response.status_code,503)

    @override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.InMemoryStorage'}, 'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
    def test_planilla_import_does_not_require_local_file_path(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from flota.models import SpreadsheetArchive
        from flota.excel_import import parse_archive
        archive=SpreadsheetArchive.objects.create(original_name='test.xlsx', extension='.xlsx',
            period_month=1, period_year=2026, file=SimpleUploadedFile('test.xlsx',b'invalid-zip'))
        self.assertEqual(parse_archive(archive), [])

    def test_canonical_domain_redirects_alias_before_login(self):
        response=self.client.get('/ingresar/',HTTP_HOST='localhost')
        self.assertEqual(response.status_code,301)
        self.assertEqual(response['Location'],'https://testserver/ingresar/')

    def test_sensitive_responses_are_not_cached(self):
        self.login()
        self.assertEqual(self.client.get('/api/auth/session')['Cache-Control'],'private, no-store')

    def test_credentials_never_return_in_session_payload(self):
        self.login()
        body=self.client.get('/api/auth/session').content.decode()
        self.assertNotIn('password',body)
        self.assertNotIn('Test-only-secret',body)

    def test_user_without_permission_cannot_start_google_flow(self):
        self.user.permissions=['departures.view']; self.user.save()
        self.login()
        self.assertEqual(self.client.get('/api/auth/google/start',{'action':'/api/admin/users'}).status_code,403)

    def test_admin_form_renders_permission_labels(self):
        self.login()
        response=self.client.get('/usuarios/')
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Lista de usuarios')
        self.assertContains(response,'Verificar con Google')

    def test_bootstrap_sets_requested_hashes_once(self):
        Provision.objects.all().delete()
        AppUser.objects.filter(name__in=['Garita','Santiago','Kevin']).update(password_hash='')
        encoded=make_password('Bootstrap-test-secret-2847')
        with patch.dict(os.environ,{name+'_PASSWORD_HASH':encoded for name in ['GARITA','SANTIAGO','KEVIN']}):
            call_command('bootstrap_cloud_users',verbosity=0)
        self.assertTrue(Provision.objects.filter(pk=1).exists())
        for name in ['Garita','Santiago','Kevin']:
            self.assertTrue(AppUser.objects.get(name=name).check_password('Bootstrap-test-secret-2847'))

    def test_bootstrap_preserves_existing_password_without_provision_marker(self):
        Provision.objects.all().delete()
        original = self.user.password_hash
        encoded = make_password('Bootstrap-test-secret-2847')
        with patch.dict(os.environ, {name+'_PASSWORD_HASH': encoded for name in ['GARITA','SANTIAGO','KEVIN']}):
            call_command('bootstrap_cloud_users', verbosity=0)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password_hash, original)

    @override_settings(STORAGES={'default':{'BACKEND':'django.core.files.storage.InMemoryStorage'}, 'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}})
    def test_remote_spreadsheet_preview_without_local_path(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from flota.models import SpreadsheetArchive
        self.user.permissions=['users.manage', 'files.view']; self.user.save()
        self.login()
        archive=SpreadsheetArchive.objects.create(original_name='test.csv',extension='.csv',
            file=SimpleUploadedFile('test.csv', b'campo,valor\nuno,dos\n'))
        response=self.client.get(f'/excel/{archive.pk}/')
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'test.csv')

    def test_supabase_public_roles_cannot_read_django_tables(self):
        from django.db import connection, transaction, DatabaseError
        from .database_security import protect_public_api
        if connection.vendor != 'postgresql':
            self.skipTest('La protección de roles requiere PostgreSQL.')
        with connection.cursor() as cursor:
            for role in ('anon', 'authenticated'):
                cursor.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', [role])
                if not cursor.fetchone():
                    cursor.execute(f'CREATE ROLE {role} NOLOGIN')
            cursor.execute('GRANT SELECT ON cloud_configuration TO anon, authenticated')
        protect_public_api()
        with connection.cursor() as cursor:
            cursor.execute("SELECT has_table_privilege('anon', 'cloud_configuration', 'SELECT')")
            self.assertFalse(cursor.fetchone()[0])
            cursor.execute("SELECT relrowsecurity FROM pg_class WHERE oid='cloud_configuration'::regclass")
            self.assertTrue(cursor.fetchone()[0])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute('SET LOCAL ROLE anon')
                    cursor.execute('SELECT * FROM cloud_configuration')
        self.assertTrue(Provision.objects.filter(pk=1).exists())


class CachedStaticStorageTests(TestCase):
    def test_falls_back_to_plain_name_without_manifest(self):
        import tempfile
        from cloud.storage import CachedStaticStorage
        with tempfile.TemporaryDirectory() as root:
            storage = CachedStaticStorage(location=root, base_url="/static/")
            self.assertEqual(storage.url("flota/styles.css"), "/static/flota/styles.css")


class ColdStartImportTests(TestCase):
    def test_startup_does_not_load_export_or_google_libraries(self):
        import subprocess, sys, os
        code = ("import django, sys; django.setup(); import cloud.urls; "
                "from django.urls import get_resolver; get_resolver().url_patterns; "
                "print(sorted(m for m in ('reportlab', 'PIL', 'google.auth', 'cryptography') if m in sys.modules))")
        from django.conf import settings
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "cloud.test_settings",
               "DJANGO_SECRET_KEY": "solo-para-medir-el-arranque-en-pruebas"}
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                                cwd=settings.BASE_DIR, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "[]")
