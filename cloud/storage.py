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
import threading
import time
from urllib.parse import quote, urlsplit
import requests
from storages.backends.s3 import S3Storage

# Firmas recientes por archivo: cada página reutiliza la misma URL unos minutos en vez
# de pedir una nueva a Supabase (más rápido, y el navegador puede guardar la imagen).
SIGNED_TTL = 240
FAILED_TTL = 60
_signed_cache = {}
_signed_lock = threading.Lock()


class SupabasePrivateStorage(S3Storage):
    """S3 sólo en el servidor; al navegador se entregan tokens limitados al objeto."""

    def url(self, name, parameters=None, expire=None, http_method=None):
        origin = os.environ['SUPABASE_URL'].rstrip('/')
        path = quote(self.bucket_name + '/' + self._normalize_name(name), safe='/')
        key = origin + '/' + path
        now = time.monotonic()
        with _signed_lock:
            cached = _signed_cache.get(key)
        if cached and cached[0] > now:
            if cached[1] is None:
                raise FileNotFoundError('El archivo no está disponible.')
            return cached[1]
        try:
            url = self._sign(origin, path, expire)
        except requests.HTTPError:
            # Un archivo que falta no se vuelve a pedir en cada página durante un minuto.
            with _signed_lock:
                _signed_cache[key] = (now + FAILED_TTL, None)
            raise
        with _signed_lock:
            _signed_cache[key] = (now + SIGNED_TTL, url)
        return url

    def _sign(self, origin, path, expire):
        # El presign S3 con session_token expondría la credencial de servicio.
        # La API Storage firma un token distinto, limitado al archivo y su vencimiento.
        secret = os.environ['SUPABASE_SERVICE_ROLE_KEY']
        response = requests.post(origin + '/storage/v1/object/sign/' + path,
            headers={'Authorization': 'Bearer ' + secret, 'apikey': secret},
            json={'expiresIn': 300}, timeout=5)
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
