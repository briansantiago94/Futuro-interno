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
