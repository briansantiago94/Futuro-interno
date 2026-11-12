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
    def check_upload(self, size, path='/configuracion/importar-base/', name='Santiago'):
        user = AppUser(pk=1, name=name, role='admin', active=True, requires_password=True, web_access_enabled=True)
        request = RequestFactory().post(path, {'database_file': SimpleUploadedFile('backup.db', b'x' * size)})
        request.session = {'app_auth_hash': session_fingerprint(user)}
        request.resolver_match = resolve(path)
        with patch('cloud.middleware.current_app_user', return_value=user):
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
