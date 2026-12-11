from django.core.files.storage import Storage
from django.core.exceptions import ImproperlyConfigured

class UnconfiguredMediaStorage(Storage):
    def _open(self, name, mode='rb'):
        raise ImproperlyConfigured('Configure el almacenamiento privado de adjuntos S3.')
    def _save(self, name, content):
        raise ImproperlyConfigured('Configure el almacenamiento privado de adjuntos S3.')
    def exists(self, name):
        return False
    def url(self, name):
        raise ImproperlyConfigured('Configure el almacenamiento privado de adjuntos S3.')


import os
from urllib.parse import quote, urlsplit
import requests
from storages.backends.s3 import S3Storage


class SupabasePrivateStorage(S3Storage):
    """S3 sólo en el servidor; al navegador se entregan tokens limitados al objeto."""

    def url(self, name, parameters=None, expire=None, http_method=None):
        # El presign S3 con session_token expondría la credencial de servicio.
        # La API Storage firma un token distinto, limitado al archivo y su vencimiento.
        origin = os.environ['SUPABASE_URL'].rstrip('/')
        secret = os.environ['SUPABASE_SERVICE_ROLE_KEY']
        path = quote(self.bucket_name + '/' + self._normalize_name(name), safe='/')
        response = requests.post(origin + '/storage/v1/object/sign/' + path,
            headers={'Authorization': 'Bearer ' + secret, 'apikey': secret},
            json={'expiresIn': min(int(expire or 300), 300)}, timeout=10)
        response.raise_for_status()
        signed = response.json()['signedURL']
        parsed = urlsplit(signed)
        if parsed.scheme or parsed.netloc or not parsed.path.startswith('/object/sign/'):
            raise ValueError('Respuesta de firma de adjunto inválida.')
        if secret in signed or 'X-Amz-Security-Token' in signed:
            raise ValueError('La firma no puede incluir credenciales del servicio.')
        return origin + '/storage/v1' + signed


from django.contrib.staticfiles.storage import ManifestStaticFilesStorage, StaticFilesStorage


class CachedStaticStorage(ManifestStaticFilesStorage):
    """Estáticos con hash en el nombre para cachearlos sin revalidar.

    Si falta el manifiesto o una entrada, sirve el nombre sin hash en lugar de
    devolver error: la página sigue funcionando, solo sin la caché larga.
    """

    manifest_strict = False

    def url(self, name, force=False):
        try:
            return super().url(name, force)
        except ValueError:
            return StaticFilesStorage.url(self, name)
