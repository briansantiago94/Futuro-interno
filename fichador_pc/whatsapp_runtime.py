"""Interactive-user sender; SYSTEM never opens or reads WhatsApp sessions."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta

from whatsapp_schedule import Ledger, ZONE, due


def user_root():
    return Path(os.environ['LOCALAPPDATA']) / 'FuturoFichador'


def bridge_root():
    return user_root() / 'zapfast-bridge'


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    os.replace(temp, path)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None


def active_session():
    from ctypes import wintypes
    sid = wintypes.DWORD()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    if not kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
        return False
    wts = ctypes.WinDLL('wtsapi32', use_last_error=True)
    value, length = ctypes.c_void_p(), wintypes.DWORD()
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE,wintypes.DWORD,ctypes.c_int,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.DWORD)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    if not wts.WTSQuerySessionInformationW(None, sid.value, 8, ctypes.byref(value), ctypes.byref(length)):
        return False
    try:
        return length.value >= 4 and ctypes.cast(value, ctypes.POINTER(ctypes.c_int)).contents.value == 0
    finally:
        wts.WTSFreeMemory(value)


def fresh_status(now=None):
    status = read_json(bridge_root() / 'status.json')
    now = time.time() if now is None else now
    return status if status and status.get('bridge') == 1 and 0 <= now - status.get('at', 0) <= 15 else None


def open_zapfast(exe, hidden=False):
    path = Path(exe)
    if not path.is_file() or path.name.casefold() != 'zapfast.exe':
        raise ValueError('No se encontro ZapFast Futuro; revisar instalacion')
    manifest = read_json(path.parent / 'Futuro-edition.json')
    if not manifest or manifest.get('sha256') != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError('La edicion instalada no coincide con ZapFast Futuro')
    env = os.environ.copy()
    env['FUTURO_FICHADOR_BRIDGE'] = '1'
    if not fresh_status():
        # Native graceful Quit persists drafts/session; do not kill its processes.
        try:
            subprocess.run([str(path), 'quit'], env=env, timeout=15,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise RuntimeError('ZapFast no se pudo cerrar normalmente; usar Salir desde su menu')
    # Oculto (archivo de WhatsApp): sigue vinculado y recibiendo sin mostrar ventana.
    args = [str(path), '--start-hidden'] if hidden else [str(path)]
    subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Sender:
    def __init__(self, root, now=lambda:datetime.now(ZONE), launcher=open_zapfast):
        self.root, self.now, self.launcher = Path(root), now, launcher
        # Ruta fija dentro de la instalacion (solo administradores escriben en app/). No se
        # toma de whatsapp/config.json: esa carpeta es editable por cualquier usuario local y
        # permitiria que una cuenta haga ejecutar un programa propio en la sesion de otra.
        self.exe = self.root / 'app' / 'ZapFast-Futuro' / 'zapfast.exe'
        self.owner = str(user_root()).casefold()
        self.ledger = Ledger(self.root / 'whatsapp' / 'envios.sqlite3')
        self.last_launch = 0
        self.next_try = 0
        self.state = {'status': 'Sin configurar', 'alert': '', 'last_sent': ''}

    def archive_writer(self):
        """True si esta cuenta de Windows captura para el archivo de WhatsApp."""
        config = read_json(Path(os.environ['ProgramData']) / 'FuturoArchivo' / 'config.json')
        if not config or config.get('version') != 1:
            return False
        from archivo_seguridad import current_sid
        return current_sid() in config.get('writer_sids', [])

    def keep_archive(self, active=True):
        # Reemplaza al supervisor separado del archivo: ZapFast debe estar siempre abierto
        # (oculto) para no perder mensajes que luego se borren.
        if not active or fresh_status() or time.time() - self.last_launch <= 60:
            return
        if self.archive_writer():
            self.last_launch = time.time()
            self.launcher(self.exe, hidden=True)

    def publish(self):
        self.state['heartbeat'] = time.time()
        atomic(user_root() / 'whatsapp-estado.json', self.state)

    def snapshot(self):
        meta = read_json(self.root / 'exportaciones' / 'historial.json')
        if not meta or not 0 <= time.time() - meta.get('at', 0) <= 45:
            state = read_json(self.root / 'estado' / 'estado.json') or {}
            raise ValueError(state.get('export_error') or 'Esperando una lectura reciente y completa del reloj')
        name = meta.get('name', '')
        if Path(name).name != name or not name.endswith('_attlog.dat'):
            raise ValueError('Nombre de archivo invalido')
        raw = (self.root / 'exportaciones' / name).read_bytes()
        if not raw or hashlib.sha256(raw).hexdigest() != meta.get('sha256'):
            raise ValueError('El historial se esta actualizando; se reintentara')
        return meta, raw

    def poll_result(self, row):
        if not row or row['owner'] != self.owner or row['status'] != 'dispatching':
            return False
        result = read_json(bridge_root() / 'results' / (row['id'] + '.json'))
        if result:
            status = result.get('status')
            if status not in ('sent', 'failed_before_send', 'uncertain'):
                return False
            if status == 'sent' and not result.get('message_id'):
                return False
            self.ledger.update(row['id'], status, result.get('code', ''), result.get('message_id') or '')
            self.next_try = time.time() + 300
            return True
        # Crash before the native app claimed the request: replay the same id/file.
        job = read_json(bridge_root() / 'jobs' / (row['id'] + '.json'))
        if job and not (bridge_root() / 'claims' / (row['id'] + '.json')).exists():
            atomic(bridge_root() / 'inbox' / (row['id'] + '.json'), job)
        return False

    def tick(self, active=True):
        now = self.now().astimezone(ZONE)
        day = now.date().isoformat()
        row = self.ledger.get(day)
        self.poll_result(row)
        row = self.ledger.get(day)
        self.state.update(alert='', status='Programacion desactivada')
        if row and row['status'] == 'sent':
            self.state.update(status='Historial enviado hoy y confirmado por WhatsApp', last_sent=day)
            self.publish(); return
        if row and row['status'] == 'uncertain':
            self.state.update(status='Envio sin confirmacion', alert='El envio anterior no tiene confirmacion. Revisa el chat; no se repetira automaticamente para evitar duplicados.')
            self.publish(); return
        if row and row['status'] == 'dispatching':
            self.state['status'] = 'Esperando confirmacion de ZapFast'
            if time.time() - row['created'] > 180:
                self.state['alert'] = 'No hay confirmacion del envio anterior. Revisa el chat; se mantiene pendiente sin reenviarlo para evitar duplicados.'
            self.publish(); return
        config = read_json(self.root / 'whatsapp' / 'config.json')
        if not config:
            self.publish(); return
        if not due(config, now) or not active:
            self.state['status'] = 'Programado de lunes a viernes a las ' + config['time']
            self.publish(); return
        if time.time() < self.next_try:
            self.state['status'] = 'Reintento pendiente; historial conservado'
            self.publish(); return
        status = fresh_status()
        if not status:
            if time.time() - self.last_launch > 60:
                self.launcher(self.exe)
                self.last_launch = time.time()
            self.state['status'] = 'Abriendo ZapFast Futuro'
            self.publish(); return
        if status.get('locked'):
            self.state.update(status='ZapFast bloqueado', alert='Desbloquea ZapFast para enviar el historial. El envio queda pendiente.')
            self.publish(); return
        account = next((a for a in status.get('accounts', []) if a.get('phone') == config['phone'] and a.get('connected')), None)
        if not account:
            if any(a.get('needs_link') for a in status.get('accounts', [])):
                self.state.update(status='WhatsApp pendiente de vincular', alert='Inicia sesion en ZapFast Futuro. Abri su ventana y escanea el QR con WhatsApp. El envio queda pendiente.')
                if time.time() - self.last_launch > 60:
                    self.launcher(self.exe)
                    self.last_launch = time.time()
            else:
                self.state.update(status='Esperando conexion de la cuenta configurada', alert='Revisa internet y que ZapFast tenga vinculada la cuenta elegida. El envio queda pendiente.')
            self.publish(); return
        if not any(c.get('id') == config['chat'] for c in account.get('chats', [])):
            self.state.update(status='Chat no disponible', alert='El chat configurado no esta disponible en esta sesion. Revisalo en Configurar WhatsApp.')
            self.publish(); return
        meta, raw = self.snapshot()
        if row and row['status'] == 'failed_before_send':
            row = self.ledger.retry_safe(day, self.owner, config)
        else:
            row = self.ledger.reserve(day, self.owner, config)
        if row['status'] != 'reserved':
            self.publish(); return
        tomorrow = (now + timedelta(days=1)).date()
        expires = int(datetime.combine(tomorrow, datetime.min.time(), tzinfo=ZONE).timestamp())
        job = {'id':row['id'], 'account':account['id'], 'chat':config['chat'], 'file':'', 'sha256':meta['sha256'], 'expires_at':expires}
        out = bridge_root() / 'outbox' / row['id'] / meta['name']
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)
        job['file'] = str(out.resolve())
        atomic(bridge_root() / 'jobs' / (row['id'] + '.json'), job)
        # Only a reserved row can be claimed; every sender sees the same daily key.
        with self.ledger.db:
            changed = self.ledger.db.execute("UPDATE jobs SET owner=?,config=?,status='dispatching' WHERE id=? AND status='reserved'",
                (self.owner, json.dumps(config,sort_keys=True), row['id'])).rowcount
        if changed:
            atomic(bridge_root() / 'inbox' / (row['id'] + '.json'), job)
        self.state['status'] = 'Enviando TODO el historial por WhatsApp'
        self.publish()


def run(root):
    import msvcrt
    folder = user_root()
    folder.mkdir(parents=True, exist_ok=True)
    lock = (folder / 'whatsapp-worker.lock').open('a+b')
    if not lock.tell(): lock.write(b'0'); lock.flush()
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return
    sender = Sender(root)
    while True:
        active = False
        try:
            active = active_session()
            sender.keep_archive(active)
        except Exception:
            pass
        try:
            sender.tick(active)
        except Exception as exc:
            text = str(exc)[:180] if type(exc) is ValueError else 'Envio pendiente (' + type(exc).__name__ + ')'
            sender.state.update(status=text, alert='')
            sender.publish()
        time.sleep(10)
