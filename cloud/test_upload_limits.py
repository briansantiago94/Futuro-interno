from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import SimpleTestCase, RequestFactory, override_settings
from django.urls import resolve

from flota.access import session_fingerprint
from flota.models import AppUser
from .middleware import CloudGuard


@override_settings(MAX_UPLOAD_BYTES=3 * 1024 * 1024, MAX_BACKUP_UPLOAD_BYTES=4 * 1024 * 1024,
                   MEDIA_CONFIGURED=True)
class BackupUploadLimitTests(SimpleTestCase):
    def check_upload(self, size, path='/configuracion/importar-base/', name='Santiago', google_verified=True):
        user = AppUser(pk=1, name=name, role='admin', active=True, requires_password=True, web_access_enabled=True,
                       is_owner=name == 'Santiago')
        request = RequestFactory().post(path, {'database_file': SimpleUploadedFile('backup.db', b'x' * size)})
        request.session = {'app_auth_hash': session_fingerprint(user)}
        request.resolver_match = resolve(path)
        with patch('cloud.middleware.current_app_user', return_value=user), \
                patch('cloud.security.has_active_admin_session', return_value=google_verified):
            return CloudGuard(lambda request: HttpResponse()).process_view(
                request, request.resolver_match.func, (), {})

    def test_desktop_database_above_three_mb_reaches_import_view(self):
        self.assertIsNone(self.check_upload(3416064))

    def test_backup_limit_includes_four_mb(self):
        self.assertIsNone(self.check_upload(4 * 1024 * 1024))

    def test_backup_over_four_mb_is_rejected(self):
        response = self.check_upload(4 * 1024 * 1024 + 1)
        self.assertEqual(response.status_code, 413)
        self.assertIn('4 MB', response.content.decode())

    def test_regular_attachments_keep_three_mb_limit(self):
        response = self.check_upload(3416064, path='/mi-usuario/foto/')
        self.assertEqual(response.status_code, 413)
        self.assertIn('3 MB', response.content.decode())

    def test_larger_backup_still_requires_santiago(self):
        self.assertEqual(self.check_upload(3416064, name='Garita').status_code, 403)

    def test_backup_requires_recent_google_verification(self):
        response = self.check_upload(1024, google_verified=False)
        self.assertEqual(response.status_code, 403)
        self.assertIn(b'verify', response.content)

    def test_owner_is_not_a_display_name(self):
        user = AppUser(pk=2, name='Santiago', role='admin', active=True, requires_password=True,
                       web_access_enabled=True, is_owner=False)
        request = RequestFactory().post('/configuracion/importar-base/', {})
        request.session = {'app_auth_hash': session_fingerprint(user)}
        request.resolver_match = resolve('/configuracion/importar-base/')
        with patch('cloud.middleware.current_app_user', return_value=user):
            response = CloudGuard(lambda request: HttpResponse()).process_view(
                request, request.resolver_match.func, (), {})
        self.assertEqual(response.status_code, 403)
