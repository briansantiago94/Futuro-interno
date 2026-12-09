"""Motor local de escritorio: atiende a Electron por stdin/stdout, sin abrir ningún puerto.

Cada línea de entrada es un JSON con una petición (cuerpo en base64) o un pedido de
respaldo; cada línea de salida es la respuesta con el mismo id.
"""
import base64
import io
import json
import os
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import unquote


_runtime_lease = None


def apply_migrations_once():
    """Serializa el inicio y conserva una concesión compartida durante toda la sesión."""
    global _runtime_lease
    from flota.services.process_lock import storage_lock, StorageBusy
    from flota.services.shared_storage import atomic_json
    from django.core.management import call_command
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor
    data = Path(os.environ['FUTURO_DATA_DIR'])
    if (data / '.restore-in-progress.json').exists():
        raise RuntimeError('Hay una restauración pendiente de recuperación. No se abrirá la base.')
    version = os.environ.get('FUTURO_APP_VERSION', 'desarrollo')
    ready = data / '.schema-ready'
    with storage_lock(data, '.startup.lock', timeout=120):
        state = {}
        if ready.exists():
            try:
                state = json.loads(ready.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                pass
        exclusive = storage_lock(data, '.runtime.lock', timeout=0)
        try:
            exclusive.__enter__()
        except StorageBusy:
            if state.get('version') != version:
                raise RuntimeError('Hay otra versión abierta. Cerrá Futuro en todas las cuentas antes de actualizar.')
            executor = MigrationExecutor(connections['default'])
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise RuntimeError('Hay cambios de esquema pendientes. Cerrá las otras sesiones antes de continuar.')
        else:
            try:
                installed = (data / '.app-version').read_text().strip() if (data / '.app-version').exists() else ''
                def parts(value):
                    return tuple(int(part) for part in value.split('.')) if value and all(part.isdigit() for part in value.split('.')) else ()
                if parts(installed) and parts(version) and parts(installed) > parts(version):
                    raise RuntimeError('La base pertenece a una versión posterior. Reinstalá la versión más reciente.')
                executor = MigrationExecutor(connections['default'])
                pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
                database = Path(connections['default'].settings_dict['NAME'])
                # Primer arranque: la base recién creada no tiene datos que respaldar.
                if database.is_file() and executor.loader.applied_migrations and (installed != version or pending):
                    from flota.services.upgrade_backup import create_upgrade_backup
                    from django.conf import settings
                    if settings.DESKTOP_POLICY:
                        from flota.services.backup_policy import create_preupgrade
                        create_preupgrade(data, version)
                    else:
                        create_upgrade_backup(version)
                call_command('migrate', interactive=False, verbosity=0)
                from django.conf import settings
                if settings.DESKTOP_POLICY:
                    from flota.services.shared_revision import install_revision_tracking
                    install_revision_tracking(connections['default'])
                (data / '.app-version').write_text(version + '\n', encoding='utf-8')
                atomic_json(ready, {'version': version})
            finally:
                exclusive.__exit__(None, None, None)
        lease = storage_lock(data, '.runtime.lock', shared=True, timeout=0)
        lease.__enter__()
        _runtime_lease = lease


def setup_application():
    if not getattr(sys, "frozen", False):
        # En desarrollo el proyecto Django está dos carpetas más arriba.
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "porteria.settings")
    import django
    django.setup()
    # La base del usuario puede venir de una versión anterior del instalador.
    # Aplicar migraciones locales antes de atender la pantalla evita esquemas desactualizados.
    apply_migrations_once()
    from django.core.wsgi import get_wsgi_application

    return get_wsgi_application()


def process_request(application, message):
    from flota.services.local_protocol import normalize_desktop_header

    body = base64.b64decode(message.get("body") or "")
    response_headers = []
    status_value = "500 Internal Server Error"

    def start_response(status, response_header_items, exc_info=None):
        nonlocal status_value, response_headers
        status_value = status
        response_headers = response_header_items

    environ = {
        "REQUEST_METHOD": message["method"],
        "SCRIPT_NAME": "",
        # WSGI espera la ruta decodificada como latin-1; Django la vuelve a leer como UTF-8.
        "PATH_INFO": unquote(message["path"], encoding="latin-1"),
        "QUERY_STRING": message.get("query", "").lstrip("?"),
        "SERVER_NAME": "app.local",
        "SERVER_PORT": "80",
        "SERVER_PROTOCOL": "HTTP/1.1",
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_HOST": "app.local",
        "CONTENT_LENGTH": str(len(body)),
    }
    for name, value in (message.get("headers") or {}).items():
        key = name.upper().replace("-", "_")
        value = normalize_desktop_header(key, value)
        if key == "CONTENT_TYPE":
            environ[key] = value
        elif key not in {"CONTENT_LENGTH", "HOST"}:
            environ[f"HTTP_{key}"] = value
    response = application(environ, start_response)
    try:
        output = b"".join(response)
    finally:
        if hasattr(response, "close"):
            response.close()
    return {
        "status": int(status_value.split(" ", 1)[0]),
        "headers": response_headers,
        "body": base64.b64encode(output).decode("ascii"),
    }


def serve_worker():
    """Atiende todas las navegaciones de una sesión, de a una por vez."""
    # El canal de respuestas queda reservado: cualquier print de Django va a stderr.
    channel = sys.stdout
    sys.stdout = sys.stderr
    channel.reconfigure(encoding="utf-8", newline="\n")
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

    def send(payload):
        channel.write(json.dumps(payload, default=str) + "\n")
        channel.flush()

    application = setup_application()
    from django.conf import settings
    from flota.services import backup_policy
    if settings.DESKTOP_POLICY:
        backup_policy.startup_backups(Path(os.environ['FUTURO_DATA_DIR']))
        backup_policy.queue = backup_policy.LastSaveQueue(Path(os.environ['FUTURO_DATA_DIR']))
    import sqlite3
    monitor = sqlite3.connect(str(Path(os.environ['FUTURO_DATA_DIR']) / 'futuro_construcciones.db'), timeout=30)
    observed_revision = monitor.execute('PRAGMA data_version').fetchone()[0]
    external_pending = False
    send({"type": "ready"})

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        request_id = None
        try:
            message = json.loads(line)
            request_id = message.get("id")
            current_revision = monitor.execute('PRAGMA data_version').fetchone()[0]
            external_pending = external_pending or current_revision != observed_revision
            observed_revision = current_revision
            if message.get("type") == "changes":
                result = {"revision": current_revision, "external": external_pending}
                if external_pending and backup_policy.queue is not None:
                    backup_policy.queue.schedule()
                external_pending = False
            elif message.get("type") == "drive_backup":
                from flota.services.database_safety import create_drive_backup_if_changed

                result = create_drive_backup_if_changed(force=bool(message.get("force")))
            else:
                result = process_request(application, message)
                observed_revision = monitor.execute('PRAGMA data_version').fetchone()[0]
            send({"id": request_id, "ok": True, "result": result})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            send({"id": request_id, "ok": False, "error": str(exc)})

    monitor.close()
    if backup_policy.queue is not None:
        backup_policy.queue.close()


def main():
    if not getattr(sys, 'frozen', False):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    if sys.argv[1:2] == ['--worker']:
        try:
            serve_worker()
        finally:
            if _runtime_lease:
                _runtime_lease.__exit__(None, None, None)
        return
    import argparse
    from flota.services.shared_storage import prepare_data, sqlite_backup, restore_offline, snapshot_offline
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare-data', metavar='SEED')
    parser.add_argument('--pre-update', action='store_true')
    parser.add_argument('--target-version', default='1.4.4')
    parser.add_argument('--select')
    parser.add_argument('--isolated', action='store_true')
    parser.add_argument('--data-dir')
    parser.add_argument('--snapshot-data')
    parser.add_argument('--backup-data')
    parser.add_argument('--restore-data')
    args = parser.parse_args()
    root = Path(args.data_dir or os.environ.get('FUTURO_DATA_DIR') or Path(os.environ.get('ProgramData', r'C:\ProgramData')) / 'FuturoConstrucciones')
    if args.pre_update:
        from flota.services.backup_policy import prepare_upgrade_offline
        result = prepare_upgrade_offline(root, args.target_version)
    elif args.prepare_data:
        result = prepare_data(root, args.prepare_data, selection=args.select,
                              profiles=[] if args.isolated else None, isolated=args.isolated)
    elif args.snapshot_data:
        result = snapshot_offline(root, args.snapshot_data)
    elif args.backup_data:
        result = {'status': 'backed_up', 'path': str(sqlite_backup(root / 'futuro_construcciones.db', args.backup_data))}
    elif args.restore_data:
        result = restore_offline(root, args.restore_data)
    else:
        parser.error('Indicá --worker, --prepare-data, --backup-data o --restore-data.')
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
