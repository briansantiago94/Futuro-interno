"""Respaldo permanente anterior a cada actualización de la aplicación."""
from datetime import datetime
from pathlib import Path
import sqlite3
from contextlib import closing
from zipfile import ZipFile, ZIP_DEFLATED

from django.conf import settings


def create_upgrade_backup(version):
    source = Path(settings.DATABASES["default"]["NAME"])
    if not source.is_file():
        return None
    safe_version = "".join(character for character in str(version) if character.isalnum() or character in ".-") or "desconocida"
    folder = source.parent / "backups" / (f"antes-{safe_version}-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    folder.mkdir(parents=True, exist_ok=False)
    target = folder / source.name
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(target)) as backup:
            original.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("El respaldo anterior a la actualización no supera la verificación de integridad.")
    media = Path(settings.MEDIA_ROOT)
    if media.is_dir():
        with ZipFile(folder / "media.zip", "w", compression=ZIP_DEFLATED) as archive:
            for file in media.rglob("*"):
                if file.is_file() and not file.is_symlink():
                    archive.write(file, file.relative_to(media).as_posix())
    config = source.parent / 'config'
    if config.is_dir():
        with ZipFile(folder / 'config.zip', 'w', compression=ZIP_DEFLATED) as archive:
            for file in config.rglob('*'):
                if file.is_file() and not file.is_symlink():
                    archive.write(file, file.relative_to(config).as_posix())
    return folder
