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
