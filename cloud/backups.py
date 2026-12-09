"""Intercambio SQLite/JSON con el escritorio. Nunca reemplaza el motor cloud."""
import gzip
import json
import sqlite3
import tempfile
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
from contextlib import closing
from itertools import groupby, islice

from django.apps import apps
from django.core import serializers
from django.core.management.color import no_style
from django.db import connection, connections, models, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.utils import timezone

from .models import Configuration


# Sesiones, verificaciones de Google y cuotas de login: nunca salen en un respaldo.
SECRET_TABLES = {'django_session', 'cloud_admingrant', 'cloud_loginbucket'}
# Credenciales que no viajan en un archivo descargable.
REDACTED_USER_FIELDS = {'password_hash': '', 'mfa_secret': '', 'mfa_last_counter': -1}
# Al importar, una cuenta nueva llega deshabilitada y sin permisos: el propietario la habilita con Google.
IMPORTED_USER_DEFAULTS = {'role': 'operator', 'permissions': [], 'active': False, 'requires_password': True,
                          'password_hash': '', 'web_access_enabled': False, 'mfa_secret': '',
                          'mfa_last_counter': -1, 'is_owner': False, 'must_change_password': False}


def data_models():
    # Machine authorization is deployment configuration, not restorable business data.
    return [model for model in apps.get_app_config('flota').get_models(include_auto_created=True)
            if model._meta.model_name != 'fichadorsync']


def temporary_path(suffix):
    handle = tempfile.NamedTemporaryFile(prefix='backup-db-', suffix=suffix, delete=False)
    handle.close()
    return Path(handle.name)


def sqlite_value(value):
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = value.astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
        return value.isoformat(' ')
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, uuid.UUID):
        return value.hex
    if isinstance(value, (Decimal, date)):
        return str(value)
    return value


def export_sqlite(redact=True):
    """redact=False sólo para la copia interna previa a una importación, guardada en almacenamiento privado."""
    path = temporary_path('.sqlite3')
    alias = 'backup_' + uuid.uuid4().hex
    config = connections['default'].settings_dict.copy()
    config.update(ENGINE='django.db.backends.sqlite3', NAME=str(path), OPTIONS={},
                  ATOMIC_REQUESTS=False, AUTOCOMMIT=True, CONN_MAX_AGE=0, TIME_ZONE=None)
    target = DatabaseWrapper(config, alias=alias)
    counts = {}
    try:
        target.disable_constraint_checking()
        # Un único snapshot consistente, incluso con escrituras concurrentes.
        with transaction.atomic():
            if connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            with target.schema_editor(atomic=False) as editor:
                for model in apps.get_models():
                    editor.create_model(model)
                editor.create_model(MigrationRecorder.Migration)
            target.disable_constraint_checking()
            with target.cursor() as output, connection.cursor() as source:
                output.execute('BEGIN')
                for model in apps.get_models(include_auto_created=True):
                    table = model._meta.db_table
                    if table in SECRET_TABLES:
                        counts[table] = 0
                        continue
                    columns = [field.column for field in model._meta.local_concrete_fields]
                    quoted = ', '.join(connection.ops.quote_name(column) for column in columns)
                    source.execute(f'SELECT {quoted} FROM {connection.ops.quote_name(table)}')
                    count = 0
                    while rows := source.fetchmany(500):
                        output.executemany(f'INSERT INTO {target.ops.quote_name(table)} ({quoted}) VALUES ({", ".join(["%s"] * len(columns))})',
                                           [[sqlite_value(value) for value in row] for row in rows])
                        count += len(rows)
                    counts[table] = count
                if redact:
                    assignments = ', '.join(f'{target.ops.quote_name(name)} = %s' for name in REDACTED_USER_FIELDS)
                    output.execute(f'UPDATE flota_appuser SET {assignments}', list(REDACTED_USER_FIELDS.values()))
                migrations = MigrationRecorder(connection).migration_qs.values_list('app', 'name', 'applied')
                output.executemany('INSERT INTO django_migrations (app, name, applied) VALUES (%s, %s, %s)',
                                   [(app, name, sqlite_value(applied)) for app, name, applied in migrations])
                output.execute('COMMIT')
        target.check_constraints()
        target.close()
        with closing(sqlite3.connect(path)) as check:
            if check.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or check.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('El respaldo generado no pasó la verificación de integridad.')
        return path, counts
    except Exception:
        target.close()
        path.unlink(missing_ok=True)
        raise


def export_json(redact=True):
    path = temporary_path('.json.gz')
    counts = {}
    try:
        with transaction.atomic(), gzip.open(path, 'wt', encoding='utf-8') as output:
            if connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            output.write('[')
            first = True
            for model in apps.get_app_config('flota').get_models():
                if model._meta.model_name == 'fichadorsync':
                    continue
                count = 0
                for obj in model.objects.order_by('pk').iterator(chunk_size=500):
                    if redact and model._meta.model_name == 'appuser':
                        for name, value in REDACTED_USER_FIELDS.items():
                            setattr(obj, name, value)
                    if not first:
                        output.write(',')
                    output.write(serializers.serialize('json', [obj]).strip()[1:-1])
                    first = False
                    count += 1
                counts[model._meta.db_table] = count
            output.write(']')
        return path, counts
    except Exception:
        path.unlink(missing_ok=True)
        raise


def decode_field(field, value):
    if value is None:
        return None
    if isinstance(field, models.JSONField) and isinstance(value, str):
        value = json.loads(value)
    value = field.to_python(value)
    if isinstance(value, datetime) and timezone.is_naive(value):
        # SQLite de Django con USE_TZ guarda UTC, no la hora local mostrada.
        value = timezone.make_aware(value, ZoneInfo('UTC'))
    return value


def sqlite_records(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as source:
        source.execute('PRAGMA query_only=ON')
        if source.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('El archivo SQLite está dañado.')
        if source.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('El archivo contiene relaciones inválidas.')
        present = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'flota_appuser' not in present:
            raise ValueError('No es un backup-db de Futuro.')
        for model in data_models():
            table = model._meta.db_table
            if table not in present:
                raise ValueError(f'Falta la tabla {table}. Actualizá el escritorio antes de exportar.')
            fields = model._meta.local_concrete_fields
            available = {row[1] for row in source.execute(f'PRAGMA table_info("{table}")')}
            if any(field.column not in available for field in fields):
                raise ValueError(f'El esquema de {table} no coincide con esta versión de la web.')
            columns = ', '.join('"' + field.column + '"' for field in fields)
            for row in source.execute(f'SELECT {columns} FROM "{table}"'):
                yield model, {field.attname: decode_field(field, value) for field, value in zip(fields, row)}


def import_users(rows):
    """Usuarios: nunca se importan credenciales, roles, permisos ni la propiedad.

    Las cuentas existentes conservan todo lo de la web (sólo se actualiza la foto).
    Las nuevas se crean con el mismo ID (para no romper relaciones), deshabilitadas
    y sin permisos; el propietario las habilita desde la web con verificación de Google.
    """
    from flota.models import AppUser
    count = 0
    for values in rows:
        existing = AppUser.objects.filter(pk=values['id']).first()
        if existing:
            if values.get('photo') is not None and values.get('photo') != existing.photo.name:
                AppUser.objects.filter(pk=existing.pk).update(photo=values.get('photo') or '')
        else:
            name = str(values.get('name') or 'Usuario')[:60]
            candidate, suffix = name, 1
            while AppUser.objects.filter(name__iexact=candidate).exists():
                suffix += 1
                candidate = f'{name} (importado {suffix})'
            # bulk_create evita save(): una importación nunca reclama la propiedad.
            AppUser.objects.bulk_create([AppUser(pk=values['id'], name=candidate, photo=values.get('photo') or '',
                                                 **IMPORTED_USER_DEFAULTS)])
        count += 1
    return count


def import_records(path):
    """Upsert por ID, sin borrar filas cloud ajenas al archivo ni emitir señales de negocio."""
    counts = {}
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SET CONSTRAINTS ALL DEFERRED')
        if path.suffix.lower() in {'.db', '.sqlite', '.sqlite3'}:
            for model, records in groupby(sqlite_records(path), key=lambda item: item[0]):
                if model._meta.model_name == 'appuser':
                    counts[model._meta.db_table] = import_users(values for _, values in records)
                    continue
                fields = model._meta.local_concrete_fields
                quote = connection.ops.quote_name
                columns = ', '.join(quote(field.column) for field in fields)
                updates = ', '.join(f'{quote(field.column)} = EXCLUDED.{quote(field.column)}' for field in fields if not field.primary_key)
                sql = (f'INSERT INTO {quote(model._meta.db_table)} ({columns}) '
                       f'VALUES ({", ".join(["%s"] * len(fields))}) '
                       f'ON CONFLICT ({quote(model._meta.pk.column)}) DO UPDATE SET {updates}')
                with connection.cursor() as cursor:
                    while batch := list(islice(records, 500)):
                        cursor.executemany(sql, [[field.get_db_prep_save(values[field.attname], connection)
                            for field in fields] for _, values in batch])
                        counts[model._meta.db_table] = counts.get(model._meta.db_table, 0) + len(batch)
        else:
            opener = gzip.open if path.suffix == '.gz' else open
            with opener(path, 'rt', encoding='utf-8') as stream:
                for obj in serializers.deserialize('json', stream):
                    if obj.object._meta.app_label != 'flota':
                        raise ValueError('El JSON solo puede contener modelos de Futuro.')
                    if obj.object._meta.model_name == 'fichadorsync':
                        continue
                    if obj.object._meta.model_name == 'appuser':
                        values = {field.attname: getattr(obj.object, field.attname)
                                  for field in obj.object._meta.local_concrete_fields}
                        values['photo'] = obj.object.photo.name if obj.object.photo else ''
                        import_users([values])
                        table = obj.object._meta.db_table
                        counts[table] = counts.get(table, 0) + 1
                        continue
                    obj.save()
                    table = obj.object._meta.db_table
                    counts[table] = counts.get(table, 0) + 1
        if not counts:
            raise ValueError('El archivo no contiene registros.')
        from .security import restore_owner_admin
        restore_owner_admin()
        connection.check_constraints()
        with connection.cursor() as cursor:
            for sql in connection.ops.sequence_reset_sql(no_style(), data_models()):
                cursor.execute(sql)
    return counts


def record_backup(counts, storage_names=()):
    names = [storage_names] if isinstance(storage_names, str) else list(storage_names)
    names = [name for name in names if name]
    row, _ = Configuration.objects.get_or_create(pk=1)
    row.values = {**row.values, 'last_backup': {'generated_at': timezone.now().isoformat(),
        'records': sum(counts.values()), 'tables': counts,
        'storage_name': names[0] if names else '', 'storage_parts': names}}
    row.save(update_fields=['values'])


def last_backup():
    row = Configuration.objects.filter(pk=1).first()
    return row.values.get('last_backup') if row else None
