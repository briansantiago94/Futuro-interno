from django.apps import AppConfig


class FlotaConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'flota'

    def ready(self):
        from django.db.backends.signals import connection_created
        connection_created.connect(configure_sqlite, dispatch_uid='futuro.sqlite.local', weak=False)


def configure_sqlite(sender, connection, **kwargs):
    if connection.vendor != 'sqlite':
        return
    name = str(connection.settings_dict['NAME'])
    if name == ':memory:' or 'mode=memory' in name:
        return
    from .services.shared_storage import local_root
    local_root(name)
    with connection.cursor() as cursor:
        cursor.execute('PRAGMA busy_timeout=30000')
        if cursor.execute('PRAGMA journal_mode').fetchone()[0].lower() != 'wal':
            cursor.execute('PRAGMA journal_mode=WAL')
        cursor.execute('PRAGMA synchronous=FULL')
