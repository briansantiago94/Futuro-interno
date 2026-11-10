"""Django usa la conexión propietaria; las API públicas de Supabase no acceden a sus tablas."""
from django.apps import apps
from django.db import connections
from django.db import transaction


def protect_public_api(sender=None, using='default', **kwargs):
    connection = connections[using]
    if connection.vendor != 'postgresql':
        return
    with transaction.atomic(using=using), connection.cursor() as cursor:
        cursor.execute("SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")
        roles = [row[0] for row in cursor.fetchall()]
        if not roles:
            return
        quoted_roles = ', '.join(connection.ops.quote_name(role) for role in roles)
        # Estos roles son de la API Supabase, no los operadores internos de Django.
        cursor.execute(f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {quoted_roles}')
        cursor.execute(f'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {quoted_roles}')
        cursor.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {quoted_roles}')
        cursor.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {quoted_roles}')
        present = set(connection.introspection.table_names(cursor))
        tables = {model._meta.db_table for model in apps.get_models(include_auto_created=True)
                  if model._meta.managed and not model._meta.proxy} | {'django_migrations'}
        for table in sorted(tables & present):
            cursor.execute(f'ALTER TABLE {connection.ops.quote_name(table)} ENABLE ROW LEVEL SECURITY')
