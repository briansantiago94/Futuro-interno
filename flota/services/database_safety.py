import os
import json
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connections

from .logging import get_logger
from .paths import backups_dir, config_dir, load_local_settings


class DatabaseSafetyError(RuntimeError):
    pass


def database_path():
    return Path(settings.DATABASES["default"]["NAME"])


def backup_path():
    """Respaldo estable creado desde Configuración o antes de una limpieza/importación."""
    return backups_dir() / load_local_settings()["backup_file"]


def automatic_backup_path():
    """Única copia automática anterior a la escritura más reciente."""
    return backups_dir() / load_local_settings()["automatic_backup_file"]


def drive_backup_path():
    """Copia periódica local; conserva el nombre histórico del archivo."""
    return backups_dir() / load_local_settings()["drive_backup_file"]


def drive_backup_state_path():
    """Firma local usada para no regenerar el respaldo si la base no cambió."""
    return config_dir() / "drive_backup_state.json"


def integrity_check(path):
    if not Path(path).is_file():
        return False, "No se encontró la base de datos."
    try:
        connection = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as exc:
        get_logger().exception("No se pudo verificar SQLite: %s", exc)
        return False, str(exc)
    return bool(result and result[0] == "ok"), result[0] if result else "Sin respuesta de SQLite"


def _create_backup_at(target, description, temporary_path=None):
    from .process_lock import storage_lock
    with storage_lock(database_path().parent, '.backup.lock'):
        return _create_backup_at_unlocked(target, description, temporary_path)


def _create_backup_at_unlocked(target, description, temporary_path=None):
    source = database_path()
    valid, detail = integrity_check(source)
    if not valid:
        raise DatabaseSafetyError(f"La base principal no supera la verificación de integridad: {detail}")

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_folder = Path(temporary_path).parent if temporary_path else target.parent
    temporary_folder.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=target.stem+'-', suffix='.tmp', dir=temporary_folder)
    os.close(descriptor)
    temporary = Path(name)
    try:
        temporary.unlink(missing_ok=True)
        source_connection = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            target_connection = sqlite3.connect(temporary)
            try:
                source_connection.backup(target_connection)
            finally:
                target_connection.close()
        finally:
            source_connection.close()
        valid, detail = integrity_check(temporary)
        if not valid:
            raise DatabaseSafetyError(f"El respaldo temporal no supera la verificación: {detail}")
        # os.replace conserva el respaldo anterior si otro proceso mantiene el archivo
        # bloqueado y el reemplazo falla. Nunca se elimina primero la copia válida.
        os.replace(temporary, target)
        get_logger().info("%s creado: %s", description, target)
        return target
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        get_logger().exception("Falló la creación del respaldo previo: %s", exc)
        if isinstance(exc, DatabaseSafetyError):
            raise
        raise DatabaseSafetyError("No fue posible crear un respaldo seguro antes de guardar cambios.") from exc


def create_backup():
    """Guarda el respaldo manual estable que luego puede restaurarse desde la interfaz."""
    return _create_backup_at(backup_path(), "Respaldo guardado")


def create_automatic_backup():
    """Actualiza sólo la copia automática, sin pisar el respaldo manual."""
    return _create_backup_at(automatic_backup_path(), "Respaldo automático")


def _database_change_signature():
    """Detecta escrituras de SQLite, incluyendo una posible bitácora WAL."""
    source = database_path()
    signature = {}
    for label, path in (("database", source), ("wal", Path(f"{source}-wal"))):
        if path.exists():
            stat = path.stat()
            signature[label] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        else:
            signature[label] = None
    return signature


def _read_drive_backup_state():
    try:
        value = json.loads(drive_backup_state_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value.get("source_signature") if isinstance(value, dict) else None


def _write_drive_backup_state(signature):
    state_path = drive_backup_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_name(f".backup-state-{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(
            {
                "source_signature": signature,
                "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, state_path)


def create_drive_backup_if_changed(force=False):
    """Actualiza respaldo_drive.db sólo cuando la base fue modificada."""
    target = drive_backup_path()
    source_signature = _database_change_signature()
    if not force and target.exists() and _read_drive_backup_state() == source_signature:
        valid, _detail = integrity_check(target)
        if valid:
            return {"created": False, "path": target}

    # El temporal queda fuera de backups para publicar únicamente el archivo
    # final después de verificarlo y reemplazarlo de forma atómica.
    temporary = config_dir() / ".respaldo_drive.tmp"
    result = _create_backup_at(target, "Respaldo periódico local", temporary_path=temporary)
    _write_drive_backup_state(source_signature)
    return {"created": True, "path": result}


def backup_info():
    path = backup_path()
    valid, detail = integrity_check(path)
    if not path.exists():
        return {"exists": False, "valid": False, "detail": detail, "path": path}
    return {
        "exists": True,
        "valid": valid,
        "detail": detail,
        "path": path,
        "created_at": datetime.fromtimestamp(path.stat().st_mtime),
    }


def drive_backup_info():
    path = drive_backup_path()
    valid, detail = integrity_check(path)
    if not path.exists():
        return {"exists": False, "valid": False, "detail": detail, "path": path}
    return {
        "exists": True,
        "valid": valid,
        "detail": detail,
        "path": path,
        "created_at": datetime.fromtimestamp(path.stat().st_mtime),
    }


def replace_database(source_path, reason):
    source = Path(source_path)
    valid, detail = integrity_check(source)
    if not valid:
        raise DatabaseSafetyError(f"El archivo seleccionado no es una base SQLite válida: {detail}")

    if os.environ.get('FUTURO_SHARED_DATA') == '1':
        raise DatabaseSafetyError('La restauración compartida requiere cerrar todas las sesiones y usar el procedimiento de mantenimiento.')
    current = database_path()
    current.parent.mkdir(parents=True, exist_ok=True)
    if current.exists():
        _create_backup_at(backups_dir() / "base_actual_antes_de_restaurar.db", "Base anterior a restaurar")
    connections.close_all()
    from contextlib import closing
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=30)) as original:
        with closing(sqlite3.connect(current, timeout=30)) as destination:
            original.backup(destination)
    valid, detail = integrity_check(current)
    if not valid:
        raise DatabaseSafetyError(f'La base restaurada no supera la verificación: {detail}')
    get_logger().warning("Base de datos restaurada mediante %s", reason)
