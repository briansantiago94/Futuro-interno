from django.test import TestCase, RequestFactory
from django.http import HttpResponse
from . import test_isolation  # noqa: F401
from .access import require_app_user, require_full_access
from .forms import AppUserCreateForm, AppUserEditForm
from .models import AppUser
from .permissions import allowed, ROUTES, KEYS
from .urls import urlpatterns


class IndividualPermissionsTests(TestCase):
    def test_every_protected_route_has_policy(self):
        for route in urlpatterns:
            callback = route.callback
            if hasattr(callback, '__wrapped__'):
                self.assertTrue(callback.__name__ in ROUTES or callback.__name__ == 'logout_view', callback.__name__)
        for values in ROUTES.values():
            self.assertTrue(set(values) <= KEYS)

    def test_legacy_and_explicit_empty_are_distinct(self):
        legacy = AppUser(name='Anterior', role='admin')
        self.assertIsNone(allowed(legacy, 'vehicle_create'))
        legacy.permissions = []
        self.assertFalse(allowed(legacy, 'vehicle_create'))

    def test_view_permission_does_not_grant_mutation(self):
        user = AppUser(name='Consulta', role='operator', permissions=['vehicles.view', 'returns.view'])
        self.assertTrue(allowed(user, 'vehicle_list'))
        self.assertFalse(allowed(user, 'vehicle_create', 'POST'))
        self.assertTrue(allowed(user, 'entry_list'))
        self.assertFalse(allowed(user, 'entry_list', 'POST'))

    def test_custom_operator_allowed_and_custom_admin_denied(self):
        def vehicle_create(request):
            return HttpResponse('ok')
        for decorator in (require_app_user, require_full_access):
            request = RequestFactory().post('/vehiculos/nuevo/')
            request.app_user = AppUser(role='operator', permissions=['vehicles.create'])
            self.assertEqual(decorator(vehicle_create)(request).status_code, 200)
            request.app_user = AppUser(pk=999, role='admin', permissions=[])
            self.assertEqual(decorator(vehicle_create)(request).status_code, 403)

    def test_user_form_persists_permissions_and_rejects_unknown_keys(self):
        data = {'name': 'Individual', 'role': 'operator', 'active': 'on',
                'custom_permissions': 'on', 'permission_selection': ['concrete.view', 'concrete.create']}
        form = AppUserCreateForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        user.refresh_from_db()
        self.assertEqual(user.permissions, ['concrete.view', 'concrete.create'])
        data['name'] = 'Otro'
        data['permission_selection'] = ['invalid.permission']
        self.assertFalse(AppUserCreateForm(data).is_valid())

    def test_self_cannot_remove_user_management(self):
        user = AppUser.objects.create(name='Admin', role='admin', requires_password=False)
        form = AppUserEditForm(user, {'name': user.name, 'role': 'admin', 'active': 'on',
                                     'custom_permissions': 'on', 'permission_selection': ['vehicles.view']}, instance=user)
        self.assertFalse(form.is_valid())
        self.assertIn('permission_selection', form.errors)
