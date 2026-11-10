from django.apps import AppConfig
from django.db.models.signals import post_migrate

class CloudConfig(AppConfig):
    name = 'cloud'
    default_auto_field = 'django.db.models.BigAutoField'

    def ready(self):
        from .database_security import protect_public_api
        post_migrate.connect(protect_public_api, sender=self, dispatch_uid='cloud.protect_public_api')
