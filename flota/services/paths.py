import json
import os
import tempfile
from pathlib import Path

from django.conf import settings


def storage_dir():
    """Directorio local persistente, independiente de la carpeta instalada."""
    value = os.environ.get("FUTURO_DATA_DIR")
    root = Path(value).expanduser() if value else settings.APP_STORAGE_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def config_dir():
    path = storage_dir() / "config"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir():
    path = storage_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backups_dir():
    path = storage_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_file():
    return config_dir() / "settings.json"


def without_retired_settings(values):
    return {key: value for key, value in values.items()
            if not key.startswith(('gemini_', 'groq_'))}


def write_settings(path, values):
    descriptor, name = tempfile.mkstemp(prefix='.settings-', suffix='.tmp', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(values, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o600)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_local_settings():
    if getattr(settings, "CLOUD_MODE", False):
        from cloud.configuration import load
        return load()
    path = settings_file()
    defaults = {
        "application_name": "Futuro Construcciones",
        "database_file": "futuro_construcciones.db",
        "backup_file": "ultimo_respaldo.db",
        "automatic_backup_file": "ultimo_respaldo_automatico.db",
        "drive_backup_file": "respaldo_drive.db",
        "log_file": "futuro_construcciones.log",
    }
    if not path.exists():
        write_settings(path, defaults)
        return defaults
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults
    if not isinstance(stored, dict):
        return defaults
    clean = without_retired_settings(stored)
    if clean != stored:
        write_settings(path, clean)
    return {**defaults, **clean}


def update_local_settings(updates):
    """Actualiza parámetros de texto sin perder futuras opciones de configuración."""
    if getattr(settings, "CLOUD_MODE", False):
        from cloud.configuration import update
        return update(without_retired_settings(updates))
    from .process_lock import storage_lock
    with storage_lock(storage_dir(), '.config.lock'):
        current = load_local_settings()
        current.update(without_retired_settings(updates))
        path = settings_file()
        write_settings(path, current)
        return current
