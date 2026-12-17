"""MB360 -> durable local outbox -> HTTPS. Never deletes records on the clock."""
import argparse
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
import threading
import urllib.request
from datetime import datetime, timezone


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def unprotect(path):
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    raw = path.read_bytes()
    buf = ctypes.create_string_buffer(raw)
    source, target = Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)):
        raise OSError('No se pudo abrir la clave protegida')
    try:
        return ctypes.string_at(target.data, target.size).decode('utf-8')
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


def security_warning(config):
    # Sin Comm Key, cualquier equipo de la red puede leer, borrar o agregar registros en el reloj.
    try:
        key = int(config.get('clave_reloj', 0))
    except (TypeError, ValueError):
        key = 0
    if key == 0:
        return 'El reloj no tiene clave de comunicación (Comm Key). Configurala en el MB360 y en clave_reloj.'
    return ''


TIME_CHECK_SECONDS = 300
# Fichadas nuevas: salen a la web apenas llegan. Entre un envío y el siguiente pasan al menos
# 2 segundos: en la hora pico, las fichadas de esos segundos viajan juntas en un solo envío.
QUICK_SEND_SECONDS = 2
QUICK_RETRY_SECONDS = 60
# Señal de vida a la web: permite avisar si la PC o el reloj dejan de funcionar.
HEARTBEAT_SECONDS = 300
# Lectura del reloj: completa cada 30 segundos (mantiene al día el DAT de WhatsApp y recupera
# cualquier aviso perdido) y, entre lecturas, avisos en vivo por la misma conexión.
FULL_READ_SECONDS = 30
# Si el reloj no acepta avisos en vivo, se vuelve a leer cada 10 segundos y se reintenta a los 10 minutos.
POLL_SECONDS = 10
LIVE_RETRY_SECONDS = 600


# Una fichada ya conocida sólo suma el botón del reloj (estado) si todavía no lo tenía.
UPSERT_EVENT = ('INSERT INTO eventos(id,fecha,estado) VALUES (?,?,?) ON CONFLICT(id,fecha) DO UPDATE '
                'SET estado=excluded.estado WHERE eventos.estado IS NULL')


def punch_state(value):
    return value if type(value) is int and 0 <= value <= 255 else None


def fichadas(batch):
    # 'estado' sólo viaja si el reloj lo informó; la web acepta lotes con y sin él.
    return {'fichadas': [{'id': i, 'fecha_hora': f, **({} if e is None else {'estado': e})} for i, f, e in batch]}


class Agent:
    def __init__(self, root, config, token, clock_factory=None, send=None, monotonic=time.monotonic, check=None, manual_request=None,
                 adjust_time=None, beat=None):
        self.root, self.config, self.token = Path(root), config, token
        self.clock_factory, self.sender, self.monotonic = clock_factory, send, monotonic
        self.checker, self.manual_request = check, manual_request
        self.db = sqlite3.connect(self.root / 'privado' / 'pendientes.sqlite3', timeout=15)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS eventos (id TEXT, fecha TEXT, enviado INTEGER DEFAULT 0, PRIMARY KEY(id,fecha))')
        # Botón apretado en el reloj (0 entrada, 1 salida, ...). Colas de versiones anteriores no lo tienen.
        if 'estado' not in {row[1] for row in self.db.execute('PRAGMA table_info(eventos)')}:
            self.db.execute('ALTER TABLE eventos ADD COLUMN estado INTEGER')
        self.db.execute('CREATE TABLE IF NOT EXISTS control (id INTEGER PRIMARY KEY CHECK(id=1), manual INTEGER NOT NULL DEFAULT 0)')
        self.db.execute('INSERT OR IGNORE INTO control(id) VALUES (1)')
        self.db.commit()
        self.manual = bool(self.db.execute('SELECT manual FROM control WHERE id=1').fetchone()[0])
        self.next_send = monotonic() if self.manual else monotonic() + 300
        self.next_quick = monotonic()
        self.beat, self.next_beat = beat, monotonic()
        self.snapshot_lock = threading.Lock()
        self.status = {'pid': os.getpid(), 'clock_error': '', 'web_error': '', 'last_read': None, 'last_send': None,
                       'sending': False, 'manual': self.manual, 'last_result': '', 'export_error': '',
                       'security_warning': security_warning(config),
                       'time_result': '', 'time_error': '', 'time_checked': None}
        self.serial = None
        # Corrección de hora del reloj (ex FuturoHoraFichador): al iniciar y cada 5 minutos,
        # igual que el envío a la web. Usa la conexión de la lectura: costo despreciable.
        self.adjust_time = adjust_time
        self.next_time_check = monotonic()
        # Se activa cuando el reloj avisa una fichada: el envío sale sin esperar la vuelta de 2 segundos.
        self.wake = None
        self.live_paused_until = 0

    def snapshot(self):
        with self.snapshot_lock:
            self.status.update(heartbeat=time.time(), pending=self.db.execute('SELECT COUNT(*) FROM eventos WHERE enviado=0').fetchone()[0])
            dest = self.root / 'estado' / 'estado.json'
            tmp = dest.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.status), encoding='utf-8')
            os.replace(tmp, dest)

    def connect_clock(self):
        if self.clock_factory is None:
            from zk import ZK
            clock = ZK(self.config['ip'], port=int(self.config.get('puerto', 4370)), timeout=8,
                       password=int(self.config.get('clave_reloj', 0)), force_udp=False, ommit_ping=False)
        else:
            clock = self.clock_factory()
        return clock.connect()

    def read_clock(self):
        device = self.connect_clock()
        try:
            self.read_device(device)
        finally:
            device.disconnect()

    def reader_cycle(self, listen=None):
        """Una vuelta de lectura: completa y, si el reloj lo acepta, avisos en vivo hasta la próxima.

        Devuelve cuántos segundos esperar antes de la vuelta siguiente."""
        started = self.monotonic()
        device = self.connect_clock()
        try:
            self.read_device(device)
            self.status['clock_error'] = ''
            if self.monotonic() < self.live_paused_until or self.config.get('avisos_en_vivo', True) is False:
                return max(0.1, POLL_SECONDS - (self.monotonic() - started))
            if listen is None:
                from en_vivo import listen
            try:
                listen(device, FULL_READ_SECONDS - (self.monotonic() - started), self.store_live, self.monotonic)
                self.status.update(live=True, live_error='')
            except Exception as exc:
                # Sin avisos en vivo sigue la lectura cada 10 segundos; se reintenta más tarde.
                self.live_paused_until = self.monotonic() + LIVE_RETRY_SECONDS
                self.status.update(live=False, live_error='Avisos en vivo no disponibles (' + type(exc).__name__ + ')')
                logging.warning(self.status['live_error'])
            return 0.1
        finally:
            device.disconnect()

    def store_live(self, user_id, stamp, state=None):
        if not re.fullmatch(r'[0-9]{1,12}', str(user_id)) or not isinstance(stamp, datetime):
            logging.warning('Aviso en vivo inválido; lo recupera la lectura completa')
            return
        with self.db:
            self.db.execute(UPSERT_EVENT, (str(user_id), stamp.strftime('%Y-%m-%dT%H:%M:%S'), punch_state(state)))
        self.status['last_live'] = datetime.now(timezone.utc).isoformat()
        if self.wake is not None:
            self.wake.set()

    def read_device(self, device):
        records = device.get_attendance()
        with self.db:
            for record in records:
                uid = str(record.user_id)
                if not re.fullmatch(r'[0-9]{1,12}', uid):
                    raise ValueError('ID inválido en reloj')
                stamp = record.timestamp.strftime('%Y-%m-%dT%H:%M:%S')
                datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S')
                self.db.execute(UPSERT_EVENT, (uid, stamp, punch_state(getattr(record, 'punch', None))))
        self.status['last_read'] = datetime.now(timezone.utc).isoformat()
        if self.clock_factory is None:
            try:
                from clock_export import export_clock
                self.serial = export_clock(device, self.root, self.serial)
                self.status['export_error'] = ''
            except Exception as exc:
                self.status['export_error'] = 'No se pudo generar historial DAT (' + type(exc).__name__ + ')'
                if type(exc) is ValueError:
                    self.status['export_error'] = str(exc)[:160]
                logging.warning(self.status['export_error'])
        self.check_time(device)

    def check_time(self, device):
        if self.adjust_time is None or self.monotonic() < self.next_time_check:
            return
        try:
            result = self.adjust_time(device)
            self.status.update(time_result=result, time_error='', time_checked=datetime.now(timezone.utc).isoformat())
            logging.info(result)
            self.next_time_check = self.monotonic() + TIME_CHECK_SECONDS
        except Exception as exc:
            # Nunca frena la lectura de fichadas; reintenta en la próxima comprobación.
            self.status['time_error'] = (str(exc) if isinstance(exc, RuntimeError) else 'No se pudo comprobar la hora del reloj (' + type(exc).__name__ + ')')[:200]
            logging.warning(self.status['time_error'])
            self.next_time_check = self.monotonic() + TIME_CHECK_SECONDS

    def pending_count(self):
        return self.db.execute('SELECT COUNT(*) FROM eventos WHERE enviado=0').fetchone()[0]

    def post_heartbeat(self, payload):
        url = self.config['url'].rstrip('/') + '/api/fichador/fichadas'
        if not url.startswith('https://'):
            raise ValueError('La web debe usar HTTPS')
        req = urllib.request.Request(url, json.dumps(payload).encode(),
            {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json', 'X-Fichador-Latido': '1'},
            method='POST')
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as response:
            return json.loads(response.read(10_000))

    def send_heartbeat(self):
        if self.beat is None or self.monotonic() < self.next_beat:
            return
        self.next_beat = self.monotonic() + HEARTBEAT_SECONDS
        try:
            self.beat({'reloj_ok': not self.status.get('clock_error'), 'pendientes': min(self.pending_count(), 10_000_000)})
        except Exception as exc:
            # La señal de vida nunca frena la lectura ni el envío de fichadas.
            logging.info('Señal de vida no enviada (%s)', type(exc).__name__)

    def post(self, payload, check=False):
        url = self.config['url'].rstrip('/') + '/api/fichador/fichadas'
        if not url.startswith('https://'):
            raise ValueError('La web debe usar HTTPS')
        req = urllib.request.Request(url, json.dumps(payload).encode(),
            {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'}, method='POST')
        if check:
            req.add_header('X-Fichador-Check', '1')
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=40) as response:
            return json.loads(response.read(100_000))

    def set_manual(self, enabled):
        with self.db:
            self.db.execute('UPDATE control SET manual=? WHERE id=1', (int(enabled),))
        self.manual = self.status['manual'] = enabled

    def confirm(self, batch):
        if not batch:
            return
        with self.db:
            self.db.executemany('UPDATE eventos SET enviado=1 WHERE id=? AND fecha=?', [row[:2] for row in batch])
        self.status['last_send'] = datetime.now(timezone.utc).isoformat()
        self.snapshot()

    def send_pending(self, manual=False):
        # Manual sends keep going until empty; each HTTPS request is still bounded.
        deadline = None if manual else self.monotonic() + 40
        size = 500 if manual else 50
        while deadline is None or self.monotonic() < deadline:
            batch = self.db.execute('SELECT id,fecha,estado FROM eventos WHERE enviado=0 ORDER BY fecha,id LIMIT ?', (size,)).fetchall()
            if not batch:
                return
            payload = fichadas(batch)
            if manual:
                checked = (self.checker or (lambda p: self.post(p, check=True)))(payload)
                if not isinstance(checked, dict) or type(checked.get('parsed')) is not int or checked['parsed'] != len(batch):
                    raise ValueError('Comprobación inválida de la web')
                found, missing = checked.get('existing'), checked.get('missing')
                if not isinstance(found, list) or not isinstance(missing, list):
                    raise ValueError('Comprobación incompleta de la web')
                indexes = found + missing
                if any(type(i) is not int for i in indexes) or sorted(indexes) != list(range(len(batch))):
                    raise ValueError('Comprobación inconsistente de la web')
                self.confirm([batch[i] for i in found])
                batch = [batch[i] for i in missing]
                if not batch:
                    continue
                payload = fichadas(batch)
            result = (self.sender or self.post)(payload)
            keys = ('parsed', 'imported', 'duplicates', 'skipped', 'unknown_people')
            if not isinstance(result, dict) or any(type(result.get(k)) is not int or result[k] < 0 for k in keys):
                raise ValueError('Confirmación inválida de la web')
            if result['parsed'] != len(batch) or result['skipped'] or result['imported'] + result['duplicates'] != len(batch):
                raise ValueError('La web no confirmó todo el lote')
            self.confirm(batch)

    def step(self):
        self.snapshot()
        try:
            self.read_clock()
            self.status['clock_error'] = ''
        except Exception as exc:
            self.status['clock_error'] = 'No se pudo leer el reloj (' + type(exc).__name__ + ')'
            logging.warning(self.status['clock_error'])
        self.poll_web()

    def poll_web(self):
        if len(self.token) < 32:
            self.status['web_error'] = 'Envio a la web no configurado; no afecta WhatsApp'
            self.snapshot()
            return
        if self.manual_request and self.manual_request():
            self.set_manual(True)
            self.next_send = self.monotonic()
        # A clock error must not block delivery of already durable pending events.
        quick = self.monotonic() >= self.next_quick and self.pending_count() > 0
        if self.monotonic() >= self.next_send or quick:
            self.next_send = self.monotonic() + 300
            self.status['sending'] = True
            self.snapshot()
            try:
                self.send_pending(manual=self.manual)
                self.status['web_error'] = ''
                self.next_quick = self.monotonic() + QUICK_SEND_SECONDS
                if self.manual:
                    self.set_manual(False)
                    self.status['last_result'] = 'Envío manual completado: no quedan fichadas pendientes.'
            except Exception as exc:
                self.status['web_error'] = 'Envío pendiente de reintento (' + type(exc).__name__ + ')'
                logging.warning(self.status['web_error'])
                self.next_quick = self.monotonic() + QUICK_RETRY_SECONDS
            finally:
                self.status['sending'] = False
                self.next_send = self.monotonic() + 300
        self.send_heartbeat()
        self.snapshot()


def start_archive_collector():
    """Archivo de WhatsApp (opcional): solo si el instalador lo configuró en esta PC."""
    try:
        from archivo_recolector import enabled, run
        if not enabled():
            return None
    except Exception as exc:
        logging.warning('Archivo de WhatsApp no disponible (%s)', type(exc).__name__)
        return None
    def target():
        try:
            run()
        except Exception as exc:
            logging.warning('Recolector del archivo detenido (%s); se reintenta', type(exc).__name__)
    thread = threading.Thread(target=target, name='archivo-whatsapp', daemon=True)
    thread.started = time.monotonic()
    thread.start()
    return thread


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--diagnostico', action='store_true')
    parser.add_argument('--whatsapp-worker', action='store_true')
    parser.add_argument('--whatsapp-open', action='store_true')
    parser.add_argument('--zapfast-exe')
    parser.add_argument('--archivo', action='store_true', help='Abre el visor del archivo de WhatsApp')
    args = parser.parse_args()
    root = Path(args.root)
    if args.archivo:
        from archivo_visor import main as visor
        visor()
        return
    if args.whatsapp_worker or args.whatsapp_open:
        from whatsapp_runtime import run, open_zapfast
        if args.whatsapp_open:
            try:
                open_zapfast(args.zapfast_exe or str(root / 'app' / 'ZapFast-Futuro' / 'zapfast.exe'))
            except (OSError, ValueError, RuntimeError) as exc:
                ctypes.windll.user32.MessageBoxW(None, str(exc), 'Futuro - ZapFast', 0x10)
                raise
        else:
            run(root)
        return
    # A machine-wide protected file lock prevents manual/automatic double starts.
    import msvcrt
    lock = (root / 'privado' / 'agente.lock').open('a+b')
    lock.seek(0)
    if not lock.read(1):
        lock.write(b'0'); lock.flush()
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return
    handler = RotatingFileHandler(root / 'privado' / 'agente.log', maxBytes=500_000, backupCount=2, encoding='utf-8')
    logging.basicConfig(handlers=[handler], level=logging.INFO, format='%(asctime)s %(message)s')
    token = ''
    try:
        token = unprotect(root / 'privado' / 'clave.bin')
    except (OSError, UnicodeError):
        logging.warning('Envio a la web no configurado; lectura LAN y exportacion siguen disponibles')
    config = json.loads((root / 'privado' / 'config.json').read_text(encoding='utf-8-sig'))
    if security_warning(config):
        logging.warning(security_warning(config))
    agent = Agent(root, config, token)
    agent.beat = agent.post_heartbeat
    if args.diagnostico:
        from zk import ZK
        from whatsapp_schedule import ZONE
        from whatsapp_runtime import Sender
        from clock_export import decode_records
        from manual_event import ManualEvent
        test_event = ManualEvent('Local\\FuturoFichadorDiagnostico-' + str(os.getpid()))
        test_event.close()
        agent.status['diagnostic_ok'] = True
        agent.snapshot()
        agent.db.close()
        return
    from manual_event import ManualEvent
    event = ManualEvent()
    agent.manual_request = event.requested
    wake = threading.Event()

    def reader():
        # Each thread owns a SQLite connection; HTTPS never blocks 10-second polling.
        adjust = None
        if config.get('ajustar_hora', True):
            from hora_reloj import ajustar as adjust
        reader_agent = Agent(root, config, token, adjust_time=adjust)
        reader_agent.status = agent.status
        reader_agent.snapshot_lock = agent.snapshot_lock
        reader_agent.wake = wake
        while True:
            started = time.monotonic()
            wait = max(0.1, POLL_SECONDS - (time.monotonic() - started))
            try:
                wait = reader_agent.reader_cycle()
            except Exception as exc:
                agent.status['clock_error'] = 'No se pudo leer el reloj (' + type(exc).__name__ + ')'
                logging.warning(agent.status['clock_error'])
                wait = max(0.1, POLL_SECONDS - (time.monotonic() - started))
            finally:
                reader_agent.snapshot()
            time.sleep(wait)
    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    archive = start_archive_collector()
    while True:
        if not thread.is_alive():
            raise RuntimeError('Se detuvo la lectura; reiniciar agente')
        if archive is not None and not archive.is_alive() and time.monotonic() - archive.started > 60:
            # Un fallo del archivo nunca detiene las fichadas: se reintenta cada minuto.
            archive = start_archive_collector()
        agent.poll_web()
        # Una fichada avisada por el reloj despierta el envío al instante.
        wake.wait(2)
        wake.clear()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        logging.error('Agente detenido (%s); el supervisor reintentará.', type(exc).__name__)
        sys.exit(1)
