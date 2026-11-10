"""Tres capas locales; purga y retención restringidas exclusivamente a backups/."""
import json
import os
import re
import shutil
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .process_lock import storage_lock
from .shared_storage import DATABASE, _snapshot_folder, _validate_snapshot, sqlite_backup, atomic_json, local_root

LAST_SAVE = 'futuro_construcciones_last_save.db'
KEEP = {'pre-upgrade', 'daily', 'weekly', 'recovery', LAST_SAVE, 'last-save.json'}


def _area(root):
    backups = root / 'backups'
    for entry in [backups, *(backups / name for name in ('pre-upgrade', 'daily', 'weekly', 'recovery'))]:
        if entry.is_symlink() or (hasattr(entry, 'is_junction') and entry.is_junction()):
            raise RuntimeError('La estructura de respaldos no admite enlaces ni puntos de unión.')
    backups.mkdir(parents=True, exist_ok=True)
    return backups


def _safe_delete(root, target):
    backups = (Path(root) / 'backups').resolve()
    target = Path(target)
    if target.parent.resolve() != backups and backups not in target.parent.resolve().parents:
        raise RuntimeError('Se rechazó una purga fuera de backups.')
    if target.is_symlink() or (hasattr(target, 'is_junction') and target.is_junction()):
        raise RuntimeError('No se purgan enlaces ni puntos de unión.')
    if target.is_dir():
        for item in target.rglob('*'):
            if item.is_symlink() or (hasattr(item, 'is_junction') and item.is_junction()):
                raise RuntimeError('La carpeta de respaldo contiene un enlace.')
        shutil.rmtree(target)
    else:
        target.unlink(missing_ok=True)


def _snapshot(root, category, label):
    parent = _area(root) / category
    parent.mkdir(parents=True, exist_ok=True)
    target = parent / label
    if target.exists():
        try:
            _validate_snapshot(target)
            return target
        except (OSError, ValueError, RuntimeError):
            pass
    temporary = parent / ('pending-' + uuid.uuid4().hex)
    _snapshot_folder(root, temporary)
    _validate_snapshot(temporary)
    if target.exists():
        _safe_delete(root, target)
    temporary.rename(target)
    return target


def create_preupgrade(root, target_version):
    root = local_root(root)
    if not (root / DATABASE).exists():
        return None
    marker = root / 'config/pre-upgrade.json'
    state = json.loads(marker.read_text(encoding='utf-8')) if marker.exists() else {}
    if state.get('target_version') == target_version:
        previous = root / 'backups/pre-upgrade' / state['label']
        _validate_snapshot(previous)
        return previous
    version_file = root / '.app-version'
    if version_file.exists():
        previous_version = version_file.read_text(encoding='utf-8').strip()
    else:
        migration = root / 'config/shared-migration.json'
        previous_version = json.loads(migration.read_text(encoding='utf-8')).get('previous_version', 'sin-version') if migration.exists() else 'sin-version'
    previous_version = re.sub(r'[^A-Za-z0-9.-]', '-', previous_version) or 'sin-version'
    label = previous_version + '--' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    target = _snapshot(root, 'pre-upgrade', label)
    atomic_json(marker, {'target_version': target_version, 'previous_version': previous_version, 'label': label})
    return target


def prepare_upgrade_offline(root, target_version):
    root = local_root(root)
    if not (root / DATABASE).exists():
        return {'status': 'new_installation'}
    with storage_lock(root, '.startup.lock'), storage_lock(root, '.runtime.lock', timeout=0), storage_lock(root, '.backup.lock'):
        return {'status': 'backed_up', 'path': str(create_preupgrade(root, target_version))}


def _last_save_locked(root):
    target = _area(root) / LAST_SAVE
    sqlite_backup(root / DATABASE, target)
    with closing(sqlite3.connect(target)) as db:
        try:
            value = db.execute('SELECT revision FROM futuro_shared_revision WHERE id=1').fetchone()[0]
        except sqlite3.OperationalError:
            value = None
    atomic_json(root / 'backups/last-save.json', {'revision': value, 'created_at': datetime.now().astimezone().isoformat()})
    return target


def refresh_last_save(root):
    root = local_root(root)
    with storage_lock(root, '.backup.lock'):
        return _last_save_locked(root)


def startup_backups(root, now=None):
    root = local_root(root)
    now = now or datetime.now().astimezone()
    if (root / '.restore-in-progress.json').exists():
        raise RuntimeError('Debe recuperarse la restauración pendiente antes de limpiar respaldos.')
    with storage_lock(root, '.operations.lock'), storage_lock(root, '.backup.lock'):
        backups = root / 'backups'
        backups.mkdir(parents=True, exist_ok=True)
        if backups.is_symlink() or (hasattr(backups, 'is_junction') and backups.is_junction()):
            raise RuntimeError('backups debe ser una carpeta local real.')
        _snapshot(root, 'daily', now.strftime('%Y-%m-%d'))
        _snapshot(root, 'weekly', now.strftime('%G-W%V'))
        _last_save_locked(root)
        # La purga comienza únicamente después de validar las nuevas copias.
        for child in list(backups.iterdir()):
            if child.name not in KEEP:
                _safe_delete(root, child)
        for category, count, pattern in [('daily', 7, r'\d{4}-\d{2}-\d{2}'), ('weekly', 4, r'\d{4}-W\d{2}')]:
            parent = backups / category
            entries = sorted([item for item in parent.iterdir() if re.fullmatch(pattern, item.name)], key=lambda item: item.name)
            for obsolete in entries[:-count]:
                _safe_delete(root, obsolete)
            for pending in list(parent.glob('pending-*')):
                _safe_delete(root, pending)
        atomic_json(root / 'config/backup-policy.json', {'version': 1, 'daily': 7, 'weekly': 4})


def available_backups(root):
    root = local_root(root)
    _area(root)
    result = []
    for category, label in [('daily', 'Diario'), ('weekly', 'Semanal'), ('pre-upgrade', 'Antes de actualizar'), ('recovery', 'Antes de restaurar')]:
        parent = root / 'backups' / category
        if not parent.exists():
            continue
        for entry in sorted(parent.iterdir(), reverse=True):
            if entry.is_dir() and (entry / 'snapshot.json').is_file():
                result.append({'id': f'{category}/{entry.name}', 'label': f'{label} · {entry.name}'})
    if (root / 'backups' / LAST_SAVE).is_file():
        result.insert(0, {'id': LAST_SAVE, 'label': 'Último guardado confirmado'})
    return result


def selected_backup(root, identifier):
    if identifier not in {item['id'] for item in available_backups(root)}:
        raise ValueError('El respaldo seleccionado no está disponible.')
    path = Path(root) / 'backups' / identifier
    if (Path(root) / 'backups').resolve() not in path.resolve().parents or path.is_symlink():
        raise ValueError('La ruta del respaldo no es válida.')
    return path


class LastSaveQueue:
    """Agrupa solicitudes concurrentes; drena el último guardado antes de cerrar el motor."""
    def __init__(self, root):
        self.root = root
        self.condition = threading.Condition()
        self.pending = False
        self.stopping = False
        self.error = None
        self.thread = threading.Thread(target=self._run, name='futuro-last-save', daemon=True)
        self.thread.start()

    def schedule(self):
        with self.condition:
            self.pending = True
            self.condition.notify()

    def _run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.pending or self.stopping)
                if not self.pending and self.stopping:
                    return
                self.pending = False
            try:
                refresh_last_save(self.root)
                self.error = None
            except Exception as error:
                self.error = str(error)
                import traceback
                traceback.print_exc()

    def close(self):
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.thread.join()


queue = None
