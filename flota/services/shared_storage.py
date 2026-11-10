"""Preparación local sin Django: respaldos SQLite consistentes y publicación idempotente."""
import json
import os
import secrets
import shutil
import sqlite3
import tempfile
import subprocess
import csv
import hashlib
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .process_lock import storage_lock

DATABASE = 'futuro_construcciones.db'


def local_root(value):
    root = Path(value).expanduser().resolve()
    if os.name == 'nt':
        import ctypes
        if str(root).startswith('\\\\') or ctypes.windll.kernel32.GetDriveTypeW(root.anchor) == 4:
            raise RuntimeError('La base compartida debe estar en un disco local, nunca en una unidad de red.')
    return root


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def validate_database(path, *, immutable=False):
    uri = Path(path).resolve().as_uri() + '?mode=ro' + ('&immutable=1' if immutable else '')
    with closing(sqlite3.connect(uri, uri=True, timeout=30)) as db:
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise RuntimeError(f'La base no supera la verificación de integridad: {path}')
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'django_migrations', 'flota_appuser', 'flota_movement'} <= tables:
            raise RuntimeError(f'El archivo no es una base de Futuro Construcciones: {path}')
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise RuntimeError(f'La base contiene relaciones inválidas: {path}')


def sqlite_backup(source, destination):
    """Nunca copiar el archivo físico: incluye las transacciones confirmadas en WAL."""
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise RuntimeError('El respaldo debe tener un destino diferente de la base en uso.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=destination.parent, prefix='.sqlite-', suffix='.tmp')
    os.close(descriptor)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=30)) as original:
            with closing(sqlite3.connect(name, timeout=30)) as copy:
                original.backup(copy, pages=256, sleep=0.05)
                # La copia debe ser autocontenida; WAL permanece solo en la base operativa.
                copy.execute('PRAGMA journal_mode=DELETE')
        validate_database(name)
        os.replace(name, destination)
    finally:
        Path(name).unlink(missing_ok=True)
    return destination


def legacy_profiles():
    """Usa el inventario de Windows; un perfil inaccesible nunca equivale a base ausente."""
    if os.name != 'nt':
        return []
    import winreg
    roots = set()
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList') as profiles:
        for index in range(winreg.QueryInfoKey(profiles)[0]):
            with winreg.OpenKey(profiles, winreg.EnumKey(profiles, index)) as profile:
                value = os.path.expandvars(winreg.QueryValueEx(profile, 'ProfileImagePath')[0])
                if not value.lower().startswith(os.environ.get('SystemRoot', r'C:\Windows').lower()):
                    roots.add(Path(value))
    result = []
    for profile in sorted(roots):
        database = profile / 'AppData/Roaming/futuro-construcciones-desktop' / DATABASE
        try:
            database.stat()
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            raise RuntimeError('No se pudo revisar un perfil anterior. Ejecutá el instalador como administrador.') from exc
        result.append(database.parent)
    return result


def _copy_folder(source, destination):
    if source.is_dir():
        # Los enlaces no se siguen: no importar carpetas ajenas a los datos de la app.
        for item in source.rglob('*'):
            if item.is_symlink() or any(parent.is_symlink() for parent in item.parents if parent != source.parent):
                raise RuntimeError(f'No se migran enlaces simbólicos: {item}')
        shutil.copytree(source, destination, dirs_exist_ok=True)


def prepare_data(root, seed, *, selection=None, profiles=None, isolated=False):
    root, seed = local_root(root), Path(seed)
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / 'config/shared-migration.json'
    database = root / DATABASE
    with storage_lock(root, '.startup.lock'):
        if (root / '.restore-in-progress.json').exists():
            raise RuntimeError('Hay una restauración incompleta. Usá el respaldo indicado en .restore-in-progress.json antes de abrir la aplicación.')
        manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
        if database.exists():
            validate_database(database)
            if manifest.get('status') not in ('complete', 'publishing') and selection != 'existing' and not isolated:
                return {'status': 'existing_confirmation_required', 'data': str(root)}
            if manifest.get('status') != 'complete':
                manifest.update(status='complete', origin=manifest.get('origin', 'base compartida existente'))
                atomic_json(manifest_path, manifest)
            _ensure_secret(root)
            return {'status': 'complete', 'data': str(root)}

        if not manifest:
            if os.name == 'nt' and profiles is None:
                running = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq futuro-backend.exe', '/FO', 'CSV', '/NH'],
                                         capture_output=True, text=True, check=True, creationflags=0x08000000)
                if any(len(row) > 1 and row[0].lower() == 'futuro-backend.exe' and row[1] != str(os.getpid())
                       for row in csv.reader(running.stdout.splitlines())):
                    raise RuntimeError('Cerrá la aplicación anterior en todas las cuentas de Windows antes de migrar.')
            candidates = []
            batch = datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '-' + secrets.token_hex(4)
            for index, source in enumerate(legacy_profiles() if profiles is None else profiles):
                source = Path(source)
                staging = root / 'backups/migracion' / batch / str(index)
                sqlite_backup(source / DATABASE, staging / DATABASE)
                _copy_folder(source / 'media', staging / 'media')
                _copy_folder(source / 'config', staging / 'config')
                candidates.append({'id': str(index), 'label': source.parents[2].name,
                                   'source': str(source), 'snapshot': str(staging),
                                   'previous_version': (source / '.app-version').read_text(encoding='utf-8').strip() if (source / '.app-version').exists() else 'sin-version'})
            manifest = {'status': 'pending', 'candidates': candidates,
                        'created_at': datetime.now().astimezone().isoformat()}
            atomic_json(manifest_path, manifest)
        candidates = manifest.get('candidates', [])
        if manifest.get('status') == 'publishing':
            previous_selection = manifest.get('selected')
            if selection is not None and selection != previous_selection:
                raise RuntimeError('Hay una migración en curso con otro origen. Finalizala antes de cambiar de base.')
            selection = previous_selection
        if len(candidates) > 1 and selection is None:
            return {'status': 'selection_required', 'candidates': candidates}
        if selection is not None:
            chosen = next((entry for entry in candidates if entry['id'] == selection), None)
            if chosen is None:
                raise RuntimeError('La selección de respaldo no es válida.')
        else:
            chosen = candidates[0] if candidates else None
        source = Path(chosen['snapshot']) if chosen else seed
        manifest.update(status='publishing', origin=chosen['source'] if chosen else 'semilla',
                        selected=chosen['id'] if chosen else None,
                        previous_version=chosen.get('previous_version', 'sin-version') if chosen else 'instalacion-nueva')
        atomic_json(manifest_path, manifest)
        # Base publicada al final: un inicio interrumpido puede repetir la copia sin mezclar orígenes.
        _copy_folder(source / 'media', root / 'media')
        _copy_folder(source / 'config', root / 'config')
        if (source / DATABASE).exists():
            sqlite_backup(source / DATABASE, database)
        elif chosen:
            raise RuntimeError('Falta la base seleccionada. No se creará una base vacía.')
        else:
            # El motor crea el esquema si el paquete no tiene semilla.
            manifest['origin'] = 'instalación nueva sin semilla'
        _ensure_secret(root)
        manifest['status'] = 'complete'
        atomic_json(manifest_path, manifest)
        return {'status': 'complete', 'data': str(root), 'origin': manifest['origin']}


def _ensure_secret(root):
    path = root / 'config/secret_key'
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48) + '\n', encoding='utf-8')


def _snapshot_folder(root, destination):
    destination = Path(destination)
    resolved = destination.resolve()
    if resolved == root.resolve() or any((root / name).resolve() == resolved or (root / name).resolve() in resolved.parents
                                        for name in ('media', 'config')):
        raise RuntimeError('El respaldo debe guardarse fuera de media y config.')
    destination.mkdir(parents=True, exist_ok=False)
    sqlite_backup(root / DATABASE, destination / DATABASE)
    for name in ('media', 'config'):
        _copy_folder(root / name, destination / name)
    files = {str(file.relative_to(destination).as_posix()): hashlib.sha256(file.read_bytes()).hexdigest()
             for file in destination.rglob('*') if file.is_file()}
    atomic_json(destination / 'snapshot.json', {'files': files, 'created_at': datetime.now().astimezone().isoformat()})
    return destination


def snapshot_offline(root, destination):
    root = local_root(root)
    with storage_lock(root, '.startup.lock'), storage_lock(root, '.runtime.lock', timeout=0):
        return {'status': 'backed_up', 'path': str(_snapshot_folder(root, destination))}


def _validate_snapshot(folder):
    manifest = json.loads((folder / 'snapshot.json').read_text(encoding='utf-8'))
    actual = {file.relative_to(folder).as_posix() for file in folder.rglob('*')
              if file.is_file() and file.relative_to(folder).as_posix() != 'snapshot.json'}
    # Las copias WAL antiguas pueden adquirir auxiliares vacíos al abrirse en lectura.
    # Nunca ignorar un WAL con contenido: podría contener transacciones no incluidas.
    extras = actual - set(manifest['files'])
    auxiliaries = {DATABASE + '-wal', DATABASE + '-shm'}
    wal = folder / (DATABASE + '-wal')
    if extras and extras <= auxiliaries and (not wal.exists() or wal.stat().st_size == 0):
        for relative in extras:
            candidate = folder / relative
            if candidate.is_symlink() or (hasattr(candidate, 'is_junction') and candidate.is_junction()):
                raise RuntimeError('El respaldo contiene una ruta no permitida.')
        actual -= extras
    if actual != set(manifest['files']) or DATABASE not in actual:
        raise RuntimeError('El respaldo contiene archivos faltantes o no registrados.')
    for relative, digest in manifest['files'].items():
        candidate = folder / relative
        file = candidate.resolve()
        if folder.resolve() not in file.parents or candidate.is_symlink():
            raise RuntimeError('El respaldo contiene una ruta no permitida.')
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f'El respaldo fue modificado o está incompleto: {relative}')
    validate_database(folder / DATABASE, immutable=True)


def _restore_database(source, current):
    with closing(sqlite3.connect(Path(source).resolve().as_uri() + '?mode=ro', uri=True, timeout=30)) as original:
        with closing(sqlite3.connect(current, timeout=30)) as destination:
            original.backup(destination)
    validate_database(current)


def restore_offline(root, source):
    root = local_root(root)
    source = Path(source)
    full = source.is_dir()
    if not full and source.resolve() == (root / DATABASE).resolve():
        raise RuntimeError('El origen de restauración no puede ser la base en uso.')
    if full:
        _validate_snapshot(source)
    else:
        validate_database(source)
    with storage_lock(root, '.startup.lock'), storage_lock(root, '.runtime.lock', timeout=0):
        current = root / DATABASE
        marker = root / '.restore-in-progress.json'
        recovering = marker.exists()
        if recovering:
            pending = json.loads(marker.read_text(encoding='utf-8'))
            if not full or source.resolve() != Path(pending['previous']).resolve():
                raise RuntimeError('Para recuperar la restauración interrumpida, usá el respaldo previo indicado en .restore-in-progress.json.')
        recovery_root = root / 'backups' / ('recovery' if (root / 'config/backup-policy.json').exists() else '')
        archive = recovery_root / ('archivos-restauracion-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        prior = None
        if recovering:
            prior = source
            for name in ('media', 'config'):
                displaced_folder = root / ('.restore-previous-' + name)
                if displaced_folder.exists():
                    archive.mkdir(parents=True, exist_ok=True)
                    displaced_folder.rename(archive / ('interrumpido-' + name))
        elif current.exists():
            prior = _snapshot_folder(root, recovery_root / ('antes-restaurar-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')))
        atomic_json(marker, {'previous': str(prior), 'source': str(source)})
        displaced = []
        try:
            if full:
                for name in ('media', 'config'):
                    target = root / name
                    previous = root / ('.restore-previous-' + name)
                    if previous.exists():
                        raise RuntimeError('Quedan archivos de una restauración anterior. Revisá el respaldo previo.')
                    if target.exists():
                        target.rename(previous)
                    displaced.append((target, previous))
                    _copy_folder(source / name, target)
            _restore_database(source / DATABASE if full else source, current)
        except Exception:
            for target, previous in reversed(displaced):
                if target.exists():
                    failed = root / ('restauracion-fallida-' + target.name + '-' + datetime.now().strftime('%H%M%S%f'))
                    target.rename(failed)
                if previous.exists():
                    previous.rename(target)
            if prior:
                _restore_database(prior / DATABASE, current)
            if not recovering:
                marker.unlink(missing_ok=True)
            raise
        for target, previous in displaced:
            if previous.exists():
                archive.mkdir(parents=True, exist_ok=True)
                previous.rename(archive / ('original-' + target.name))
        (root / '.schema-ready').unlink(missing_ok=True)
        marker.unlink(missing_ok=True)
    return {'status': 'restored', 'data': str(root)}
