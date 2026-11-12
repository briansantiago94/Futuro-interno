"""Bloquea PostgREST sin alterar los permisos del propietario usado por Django."""
from django.db import connections, transaction


def apply_postgresql_exposure_hardening(using='default'):
    connection = connections[using]
    if connection.vendor != 'postgresql':
        return 0
    with transaction.atomic(using=using), connection.cursor() as cursor:
        cursor.execute("SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")
        roles = ['PUBLIC'] + [connection.ops.quote_name(row[0]) for row in cursor.fetchall()]
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        tables = [row[0] for row in cursor.fetchall()]
        for table in tables:
            quoted = 'public.' + connection.ops.quote_name(table)
            cursor.execute(f'ALTER TABLE {quoted} ENABLE ROW LEVEL SECURITY')
            for role in roles:
                cursor.execute(f'REVOKE ALL ON TABLE {quoted} FROM {role}')
        for role in roles:
            cursor.execute(f'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {role}')
            cursor.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {role}')
            cursor.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {role}')
    return len(tables)


def protect_public_api(sender=None, using='default', **kwargs):
    return apply_postgresql_exposure_hardening(using)
