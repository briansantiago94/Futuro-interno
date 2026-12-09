"""Controles de la auditoría de seguridad: clave inicial, sesiones y delegación de permisos."""
from django.test import TestCase

from .models import AppUser


class InitialPasswordTests(TestCase):
    def setUp(self):
        self.user = AppUser.objects.get(name='Santiago')
        AppUser.objects.filter(pk=self.user.pk).update(must_change_password=True)

    def test_initial_password_only_allows_choosing_a_new_one(self):
        self.client.post('/ingresar/', {'user_id': self.user.pk, 'password': '1573'})
        self.assertRedirects(self.client.get('/'), '/mi-usuario/clave-inicial/')
        self.assertRedirects(self.client.get('/usuarios/'), '/mi-usuario/clave-inicial/')
        rejected = self.client.post('/mi-usuario/clave-inicial/', {
            'current_password': '1573', 'new_password': '1573', 'confirm_password': '1573'})
        self.assertEqual(rejected.status_code, 200)
        weak = self.client.post('/mi-usuario/clave-inicial/', {
            'current_password': '1573', 'new_password': '12345678', 'confirm_password': '12345678'})
        self.assertEqual(weak.status_code, 200)
        response = self.client.post('/mi-usuario/clave-inicial/', {
            'current_password': '1573', 'new_password': 'Garita-propia-2847', 'confirm_password': 'Garita-propia-2847'})
        self.assertRedirects(response, '/', fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_migration_flags_known_initial_password(self):
        from importlib import import_module
        from django.contrib.auth.hashers import make_password
        from django.apps import apps as global_apps
        migration = import_module('flota.migrations.0049_owner_and_initial_password')
        AppUser.objects.filter(pk=self.user.pk).update(must_change_password=False, password_hash=make_password('1573'))

        class Editor:
            class connection:
                alias = 'default'
        migration.mark_owner_and_initial_passwords(global_apps, Editor)
        self.assertTrue(AppUser.objects.get(pk=self.user.pk).must_change_password)


class SessionInvalidationTests(TestCase):
    def test_password_change_elsewhere_closes_open_session(self):
        user = AppUser.objects.create(name='Operador sesión', role=AppUser.ROLE_ADMIN, requires_password=False)
        self.client.post('/ingresar/', {'user_id': user.pk})
        self.assertEqual(self.client.get('/').status_code, 200)
        user.set_password('Otra-clave-2847')
        user.requires_password = True
        user.save()
        self.assertRedirects(self.client.get('/'), '/ingresar/', fetch_redirect_response=False)

    def test_sessions_are_stored_server_side(self):
        from django.conf import settings
        self.assertEqual(settings.SESSION_ENGINE, 'django.contrib.sessions.backends.db')


class DelegatedUserManagementTests(TestCase):
    def setUp(self):
        self.manager = AppUser.objects.create(name='Encargado', role=AppUser.ROLE_OPERATOR, requires_password=False,
                                              permissions=['users.manage', 'departures.view'])
        self.client.post('/ingresar/', {'user_id': self.manager.pk})

    def create(self, **extra):
        data = {'name': 'Nuevo operador', 'role': 'operator', 'active': 'on', 'custom_permissions': 'on',
                'permission_selection': ['departures.view']}
        data.update(extra)
        return self.client.post('/usuarios/nuevo/', data)

    def test_manager_cannot_create_admin_or_grant_missing_permissions(self):
        self.create(name='Admin falso', role='admin')
        self.create(name='Con permisos ajenos', permission_selection=['backup.restore'])
        self.create(name='Con rol completo', custom_permissions='')
        self.assertFalse(AppUser.objects.filter(name__in=['Admin falso', 'Con permisos ajenos', 'Con rol completo']).exists())
        self.assertEqual(self.create().status_code, 302)
        self.assertEqual(AppUser.objects.get(name='Nuevo operador').permissions, ['departures.view'])

    def test_manager_cannot_raise_own_permissions_or_edit_admins(self):
        self.client.post(f'/usuarios/{self.manager.pk}/editar/', {
            'name': 'Encargado', 'role': 'operator', 'active': 'on', 'custom_permissions': 'on',
            'permission_selection': ['users.manage', 'departures.view', 'backup.restore']})
        self.manager.refresh_from_db()
        self.assertNotIn('backup.restore', self.manager.permissions)
        admin = AppUser.objects.get(name='Santiago')
        self.client.post(f'/usuarios/{admin.pk}/editar/', {
            'name': 'Santiago', 'role': 'operator', 'active': 'on', 'custom_permissions': 'on',
            'permission_selection': ['departures.view']})
        admin.refresh_from_db()
        self.assertEqual(admin.role, AppUser.ROLE_ADMIN)


class DesktopLoginLimitTests(TestCase):
    def test_lockout_is_per_account_not_per_address(self):
        from django.conf import settings
        user = AppUser.objects.create(name='Con clave', role=AppUser.ROLE_OPERATOR)
        user.set_password('Correcta-2847-x')
        user.save()
        for index in range(settings.LOGIN_FAILURE_LIMIT):
            self.client.post('/ingresar/', {'user_id': user.pk, 'password': 'mal'}, REMOTE_ADDR=f'10.0.0.{index}')
        response = self.client.post('/ingresar/', {'user_id': user.pk, 'password': 'Correcta-2847-x'}, REMOTE_ADDR='10.0.0.99')
        self.assertEqual(response.status_code, 429)


class DesktopMediaTests(TestCase):
    def setUp(self):
        import tempfile
        from django.test import override_settings
        from pathlib import Path
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for relative in ('usuarios/garita/foto.png', 'asistencia/2026/11/fichadas.dat', 'excel/2026/11/libro.xlsx',
                         'otros/nota.txt', 'excel/2026/11/pagina.html'):
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_bytes(b'contenido')
        override = override_settings(MEDIA_ROOT=root)
        override.enable()
        self.addCleanup(override.disable)

    def get(self, path):
        # FileResponse keeps the file open; Windows can't delete the temp dir otherwise.
        response = self.client.get(path)
        response.close()
        return response

    def login(self, **fields):
        user = AppUser.objects.create(name=fields.pop('name', 'Visor'), requires_password=False, **fields)
        self.client.post('/ingresar/', {'user_id': user.pk})
        return user

    def test_profile_photos_are_public_but_records_need_login(self):
        self.assertEqual(self.get('/media/usuarios/garita/foto.png').status_code, 200)
        for path in ('/media/asistencia/2026/11/fichadas.dat', '/media/excel/2026/11/libro.xlsx', '/media/otros/nota.txt'):
            self.assertEqual(self.get(path).status_code, 403)

    def test_operator_needs_the_matching_permission(self):
        self.login(role=AppUser.ROLE_OPERATOR, permissions=['files.view'])
        self.assertEqual(self.get('/media/excel/2026/11/libro.xlsx').status_code, 200)
        self.assertEqual(self.get('/media/asistencia/2026/11/fichadas.dat').status_code, 403)
        self.assertEqual(self.get('/media/otros/nota.txt').status_code, 403)

    def test_active_content_downloads_and_traversal_is_rejected(self):
        self.login(role=AppUser.ROLE_ADMIN)
        response = self.get('/media/excel/2026/11/pagina.html')
        self.assertEqual(response['Content-Type'], 'application/octet-stream')
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(self.get('/media/../porteria/settings.py').status_code, 404)


class SecurityHeaderTests(TestCase):
    def test_csp_blocks_inline_scripts_and_external_origins(self):
        response = self.client.get('/ingresar/')
        policy = response['Content-Security-Policy']
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", policy)
        self.assertIn("object-src 'none'", policy)
        self.assertIn('camera=()', response['Permissions-Policy'])

    def test_templates_have_no_inline_scripts(self):
        import re
        from pathlib import Path
        for template in Path(__file__).resolve().parent.joinpath('templates').rglob('*.html'):
            source = template.read_text(encoding='utf-8')
            for tag in re.findall(r'<script\b[^>]*>', source):
                with self.subTest(template=template.name, tag=tag):
                    self.assertTrue('src=' in tag or 'application/json' in tag, tag)
