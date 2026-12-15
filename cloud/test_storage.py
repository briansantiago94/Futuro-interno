import os
from unittest.mock import patch, Mock
from django.test import SimpleTestCase
import requests
from . import storage as storage_module
from .storage import SupabasePrivateStorage

class PrivateStorageTests(SimpleTestCase):
    def setUp(self):
        storage_module._signed_cache.clear()

    def storage(self):
        return SupabasePrivateStorage(bucket_name='futuro-adjuntos', access_key='ref',
            secret_key='anon', security_token='server-secret', region_name='us-east-1')

    def signed(self, value):
        response=Mock(); response.json.return_value={'signedURL':value}
        return response

    @patch.dict(os.environ, {'SUPABASE_URL':'https://ref.supabase.co','SUPABASE_SERVICE_ROLE_KEY':'server-secret'})
    def test_download_url_is_object_scoped_and_expiry_capped(self):
        with patch('cloud.storage.requests.post',return_value=self.signed('/object/sign/futuro-adjuntos/test.txt?token=object-token')) as post:
            url=self.storage().url('test.txt',expire=9999)
        self.assertEqual(url,'https://ref.supabase.co/storage/v1/object/sign/futuro-adjuntos/test.txt?token=object-token')
        self.assertNotIn('server-secret',url)
        self.assertEqual(post.call_args.kwargs['json'],{'expiresIn':300})

    @patch.dict(os.environ, {'SUPABASE_URL':'https://ref.supabase.co','SUPABASE_SERVICE_ROLE_KEY':'server-secret'})
    def test_rejects_service_token_in_signed_response(self):
        with patch('cloud.storage.requests.post',return_value=self.signed('/object/sign/test?token=server-secret')):
            with self.assertRaises(ValueError):self.storage().url('test.txt')

    @patch.dict(os.environ, {'SUPABASE_URL':'https://ref.supabase.co','SUPABASE_SERVICE_ROLE_KEY':'server-secret'})
    def test_rejects_foreign_signed_url(self):
        with patch('cloud.storage.requests.post',return_value=self.signed('https://evil.invalid/object/sign/test')):
            with self.assertRaises(ValueError):self.storage().url('test.txt')

    @patch.dict(os.environ, {'SUPABASE_URL':'https://ref.supabase.co','SUPABASE_SERVICE_ROLE_KEY':'server-secret'})
    def test_signed_url_is_reused_for_a_few_minutes(self):
        with patch('cloud.storage.requests.post',return_value=self.signed('/object/sign/futuro-adjuntos/foto.jpg?token=t')) as post:
            first=self.storage().url('foto.jpg')
            second=self.storage().url('foto.jpg')
        self.assertEqual(first, second)
        self.assertEqual(post.call_count, 1)

    @patch.dict(os.environ, {'SUPABASE_URL':'https://ref.supabase.co','SUPABASE_SERVICE_ROLE_KEY':'server-secret'})
    def test_missing_file_is_not_requested_on_every_page(self):
        failed=Mock(); failed.raise_for_status.side_effect=requests.HTTPError('400')
        with patch('cloud.storage.requests.post',return_value=failed) as post:
            with self.assertRaises(requests.HTTPError): self.storage().url('falta.jpg')
            with self.assertRaises(FileNotFoundError): self.storage().url('falta.jpg')
        self.assertEqual(post.call_count, 1)
