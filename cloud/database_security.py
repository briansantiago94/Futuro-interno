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


def install_rls_trigger(using='default'):
    connection = connections[using]
    if connection.vendor != 'postgresql':
        return
    with transaction.atomic(using=using), connection.cursor() as cursor:
        cursor.execute("""
            CREATE OR REPLACE FUNCTION public.futuro_enable_new_table_rls()
            RETURNS event_trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
            DECLARE command record; api_role text;
            BEGIN
                FOR command IN SELECT * FROM pg_event_trigger_ddl_commands() LOOP
                    IF command.schema_name = 'public' AND command.object_type IN ('table', 'partitioned table') THEN
                        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', command.object_identity);
                        EXECUTE format('REVOKE ALL ON TABLE %s FROM PUBLIC', command.object_identity);
                        FOR api_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') LOOP
                            EXECUTE format('REVOKE ALL ON TABLE %s FROM %I', command.object_identity, api_role);
                        END LOOP;
                    END IF;
                END LOOP;
            END $$
        """)
        cursor.execute("SELECT 1 FROM pg_event_trigger WHERE evtname='futuro_rls_auto_enable'")
        if not cursor.fetchone():
            cursor.execute("CREATE EVENT TRIGGER futuro_rls_auto_enable ON ddl_command_end WHEN TAG IN ('CREATE TABLE', 'CREATE TABLE AS', 'SELECT INTO') EXECUTE FUNCTION public.futuro_enable_new_table_rls()")
