"""SYSTEM collector. Only encrypted producer events from configured user spools."""
import json
import os
from pathlib import Path
import time
from vault import Vault, MAX_EVENT
from windows_security import current_sid


def root_dir():
    return Path(os.environ['ProgramData']) / 'FuturoArchivo'


def load_config(root=None):
    root = root or root_dir()
    config = json.loads((root / 'config.json').read_text(encoding='utf-8-sig'))
    if config.get('version') != 1 or not config.get('reader_sid', '').startswith('S-1-5-'):
        raise ValueError('Configuración de archivo inválida')
    return config


def collect_once(vault, profiles):
    imported = rejected = 0
    for profile in profiles:
        spool = Path(profile) / 'AppData/Local/FuturoArchivo/pendientes'
        if not spool.is_dir():
            continue
        for path in list(spool.glob('*.fva'))[:500]:
            try:
                # Never interpret producer paths as instructions to read another file.
                if path.is_symlink() or not path.resolve().is_relative_to(spool.resolve()):
                    rejected += 1; continue
                with path.open('rb') as source:
                    blob = source.read(MAX_EVENT + 1)
                vault.ingest(blob)
                path.unlink()
                imported += 1
            except (OSError, ValueError, TypeError, KeyError):
                # Preserve failed input for retry/inspection; never erase business data.
                rejected += 1
    return imported, rejected


def run():
    if current_sid() != 'S-1-5-18':
        raise PermissionError('El recolector solo se ejecuta mediante su tarea de Windows')
    root = root_dir()
    config = load_config(root)
    vault = Vault(root / 'privado/archivo.sqlite3')
    try:
        while True:
            try:
                imported, rejected = collect_once(vault, config['profiles'])
                pending = vault.db.execute('SELECT count(*) FROM errors').fetchone()[0]
                status = dict(at=time.time(), imported=imported, rejected=rejected,
                              error='Hay eventos pendientes de revisar' if rejected else f'{pending} descargas pendientes' if pending else '')
            except Exception as exc:
                status = dict(at=time.time(), error='Recolector: ' + type(exc).__name__)
            status_path = root / 'estado.json'
            temp = status_path.with_suffix('.tmp')
            temp.write_text(json.dumps(status), encoding='utf-8')
            os.replace(temp, status_path)
            time.sleep(2)
    finally:
        vault.close()
