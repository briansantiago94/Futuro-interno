import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

from agente import Agent


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ('privado','estado'):
            (self.root/name).mkdir()
        self.clock_time = 0
        self.device = Mock()
        self.device.get_attendance.return_value = [SimpleNamespace(user_id='123',timestamp=datetime(2026,11,13,7,30))]
        self.clock = Mock()
        self.clock.connect.return_value = self.device
        self.sent = []
        def send(payload):
            self.sent.append(payload)
            return {'parsed':len(payload['fichadas']),'imported':len(payload['fichadas']),'duplicates':0,'skipped':0,'unknown_people':0}
        self.agent = Agent(self.root, {'url':'https://example.test'}, 'x'*48,
            clock_factory=lambda:self.clock, send=send, monotonic=lambda:self.clock_time)
        self.addCleanup(self.agent.db.close)

    def test_sends_clock_button_when_known(self):
        self.device.get_attendance.return_value = [
            SimpleNamespace(user_id='123', timestamp=datetime(2026,11,13,7,30), punch=0),
            SimpleNamespace(user_id='123', timestamp=datetime(2026,11,13,16), punch=1),
            SimpleNamespace(user_id='123', timestamp=datetime(2026,11,13,17), punch='x'),
        ]
        self.agent.step()
        self.assertEqual(self.sent[0]['fichadas'], [
            {'id':'123','fecha_hora':'2026-11-13T07:30:00','estado':0},
            {'id':'123','fecha_hora':'2026-11-13T16:00:00','estado':1},
            {'id':'123','fecha_hora':'2026-11-13T17:00:00'},
        ])
        self.assertEqual(self.agent.db.execute('SELECT COUNT(*) FROM eventos WHERE enviado=0').fetchone()[0], 0)

    def test_upgrades_old_queue_and_keeps_pending_events(self):
        self.agent.db.close()
        import sqlite3
        path = self.root/'privado'/'pendientes.sqlite3'
        path.unlink()
        old = sqlite3.connect(path)
        old.execute('CREATE TABLE eventos (id TEXT, fecha TEXT, enviado INTEGER DEFAULT 0, PRIMARY KEY(id,fecha))')
        old.execute("INSERT INTO eventos(id,fecha) VALUES ('123','2026-11-13T07:30:00')")
        old.commit(); old.close()
        self.device.get_attendance.return_value = [SimpleNamespace(user_id='123', timestamp=datetime(2026,11,13,7,30), punch=0)]
        sent = []
        def send(payload):
            sent.append(payload)
            return {'parsed':len(payload['fichadas']),'imported':len(payload['fichadas']),'duplicates':0,'skipped':0,'unknown_people':0}
        agent = Agent(self.root, {'url':'https://example.test'}, 'x'*48,
            clock_factory=lambda:self.clock, send=send, monotonic=lambda:self.clock_time)
        self.addCleanup(agent.db.close)
        agent.step()
        self.assertEqual(sent, [{'fichadas':[{'id':'123','fecha_hora':'2026-11-13T07:30:00','estado':0}]}])

    def test_sends_new_punches_within_seconds_and_only_once(self):
        self.agent.step()
        self.assertEqual(len(self.sent),1)
        for t in range(10,301,10):
            self.clock_time=t
            self.agent.step()
        self.assertEqual(len(self.sent),1)
        # La vuelta de los 5 minutos (t=300) dejó 2 segundos de espera hasta el próximo envío.
        self.device.get_attendance.return_value.append(SimpleNamespace(user_id='123',timestamp=datetime(2026,11,13,16)))
        self.clock_time=301;self.agent.step()
        self.assertEqual(len(self.sent),1)
        self.clock_time=302;self.agent.step()
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.sent[1]['fichadas'],[{'id':'123','fecha_hora':'2026-11-13T16:00:00'}])
        # Fichadas seguidas (hora pico): las de esos 2 segundos viajan juntas.
        for hour in (17, 18):
            self.device.get_attendance.return_value.append(SimpleNamespace(user_id='123',timestamp=datetime(2026,11,13,hour)))
        self.clock_time=303;self.agent.step()
        self.assertEqual(len(self.sent),2)
        self.clock_time=304;self.agent.step()
        self.assertEqual(len(self.sent),3)
        self.assertEqual(len(self.sent[2]['fichadas']),2)

    def test_failed_quick_send_waits_a_minute(self):
        self.agent.sender=Mock(side_effect=TimeoutError)
        self.agent.step()
        self.clock_time=30;self.agent.step()
        self.assertEqual(self.agent.sender.call_count,1)
        self.clock_time=60;self.agent.step()
        self.assertEqual(self.agent.sender.call_count,2)

    def test_heartbeat_every_five_minutes_with_clock_state(self):
        beats=[]
        self.agent.beat=beats.append
        self.agent.sender=Mock(side_effect=TimeoutError)
        self.agent.step()
        self.assertEqual(beats,[{'reloj_ok':True,'pendientes':1}])
        self.device.get_attendance.side_effect=OSError
        self.clock_time=200;self.agent.step()
        self.assertEqual(len(beats),1)
        self.clock_time=300;self.agent.step()
        self.assertEqual(beats[-1],{'reloj_ok':False,'pendientes':1})

    def test_heartbeat_failure_never_blocks_sending(self):
        self.agent.beat=Mock(side_effect=OSError)
        self.agent.step()
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.agent.status['web_error'],'')

    def test_retries_after_timeout_and_clock_error(self):
        self.agent.read_clock()
        self.agent.sender=Mock(side_effect=TimeoutError)
        self.clock_time=300;self.agent.step()
        self.assertEqual(self.agent.db.execute('SELECT enviado FROM eventos').fetchone()[0],0)
        self.assertIn('reintento',self.agent.status['web_error'])
        self.device.get_attendance.side_effect=OSError
        self.agent.sender=lambda p:{'parsed':1,'imported':0,'duplicates':1,'skipped':0,'unknown_people':1}
        self.clock_time=600;self.agent.step()
        self.assertEqual(self.agent.db.execute('SELECT enviado FROM eventos').fetchone()[0],1)

    def test_rejects_partial_or_invalid_ack(self):
        self.agent.read_clock()
        for ack in [{}, {'parsed':1,'imported':0,'duplicates':0,'skipped':0,'unknown_people':0},
                    {'parsed':True,'imported':1,'duplicates':0,'skipped':0,'unknown_people':0}]:
            self.agent.sender=lambda p:ack
            with self.assertRaises(ValueError):self.agent.send_pending()
        self.assertEqual(self.agent.db.execute('SELECT enviado FROM eventos').fetchone()[0],0)

    def test_restart_preserves_confirmed_records(self):
        self.agent.read_clock();self.agent.send_pending()
        other=Agent(self.root,{},'x'*48,clock_factory=lambda:self.clock,send=Mock())
        try:
            other.read_clock();other.send_pending();other.sender.assert_not_called()
        finally:other.db.close()

    def test_invalid_read_rolls_back_whole_read(self):
        self.device.get_attendance.return_value.append(SimpleNamespace(user_id='abc',timestamp=datetime.now()))
        with self.assertRaises(ValueError):self.agent.read_clock()
        self.assertEqual(self.agent.db.execute('SELECT COUNT(*) FROM eventos').fetchone()[0],0)
        self.device.disconnect.assert_called_once()

    def test_fifty_record_batches(self):
        self.device.get_attendance.return_value=[SimpleNamespace(user_id=str(i),timestamp=datetime(2026,11,13,7,30)) for i in range(123)]
        self.agent.read_clock();self.agent.send_pending()
        self.assertEqual([len(p['fichadas']) for p in self.sent],[50,50,23])

    def all_missing(self, payload):
        return {'parsed': len(payload['fichadas']), 'existing': [], 'missing': list(range(len(payload['fichadas'])))}

    def test_manual_drains_large_batches_without_five_minute_wait(self):
        self.device.get_attendance.return_value=[SimpleNamespace(user_id=str(i), timestamp=datetime(2026,11,13,7,30)) for i in range(1201)]
        def slow_check(payload):
            self.clock_time += 50
            return self.all_missing(payload)
        self.agent.checker=slow_check
        self.agent.manual_request=Mock(side_effect=[True,False])
        self.agent.step()
        self.assertEqual([len(p['fichadas']) for p in self.sent], [500,500,201])
        self.assertEqual(self.agent.db.execute('SELECT COUNT(*) FROM eventos WHERE enviado=0').fetchone()[0],0)
        self.assertFalse(self.agent.manual)
        self.agent.step()
        self.assertEqual(len(self.sent),3)

    def test_manual_skips_web_existing_and_posts_only_missing(self):
        self.device.get_attendance.return_value.append(SimpleNamespace(user_id='456',timestamp=datetime(2026,11,13,16)))
        self.agent.read_clock()
        self.agent.checker=lambda p:{'parsed':2,'existing':[0],'missing':[1]}
        self.agent.send_pending(manual=True)
        self.assertEqual(self.sent,[{'fichadas':[{'id':'456','fecha_hora':'2026-11-13T16:00:00'}]}])
        self.assertEqual(self.agent.db.execute('SELECT COUNT(*) FROM eventos WHERE enviado=0').fetchone()[0],0)

    def test_manual_all_on_web_never_posts_events(self):
        self.agent.read_clock()
        self.agent.checker=lambda p:{'parsed':1,'existing':[0],'missing':[]}
        self.agent.send_pending(manual=True)
        self.assertEqual(self.sent,[])
        self.assertEqual(self.agent.db.execute('SELECT enviado FROM eventos').fetchone()[0],1)

    def test_invalid_check_never_acknowledges_local_rows(self):
        self.agent.read_clock()
        for reply in [{}, {'parsed':1,'existing':[0],'missing':[0]}, {'parsed':1,'existing':[],'missing':[True]},
                      {'parsed':1,'existing':[],'missing':[]}]:
            self.agent.checker=lambda p:reply
            with self.assertRaises(ValueError):self.agent.send_pending(manual=True)
            self.assertEqual(self.agent.db.execute('SELECT enviado FROM eventos').fetchone()[0],0)
        self.assertEqual(self.sent,[])

    def test_manual_error_persists_request_across_restart(self):
        self.agent.read_clock()
        self.agent.checker=Mock(side_effect=TimeoutError)
        self.agent.manual_request=Mock(return_value=True)
        self.agent.poll_web()
        self.assertTrue(self.agent.manual)
        self.assertFalse(self.agent.status['sending'])
        other=Agent(self.root,{},'x'*48,check=self.all_missing,send=lambda p:{'parsed':1,'imported':1,'duplicates':0,'skipped':0,'unknown_people':0},monotonic=lambda:0)
        try:
            self.assertEqual(other.next_send,0)
            other.poll_web()
            self.assertFalse(other.manual)
            self.assertEqual(other.db.execute('SELECT enviado FROM eventos').fetchone()[0],1)
        finally:other.db.close()

    def test_manual_empty_queue_does_not_contact_web(self):
        self.agent.checker=Mock()
        self.agent.manual_request=Mock(return_value=True)
        self.agent.poll_web()
        self.agent.checker.assert_not_called()
        self.assertFalse(self.agent.manual)
        self.assertEqual(self.sent,[])

    def test_web_configuration_is_not_required_to_read_clock(self):
        self.agent.token=''
        self.agent.step()
        self.assertIsNotNone(self.agent.status['last_read'])
        self.assertEqual(self.agent.db.execute('SELECT COUNT(*) FROM eventos').fetchone()[0],1)
        self.assertEqual(self.sent,[])


if __name__=='__main__':unittest.main()


class LiveReaderTest(unittest.TestCase):
    """Avisos en vivo: el reloj informa cada fichada al instante, entre lecturas completas."""

    def setUp(self):
        import threading
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for name in ('privado', 'estado'):
            (root / name).mkdir()
        self.now = 0
        self.device = Mock()
        self.device.get_attendance.return_value = []
        clock = Mock()
        clock.connect.return_value = self.device
        self.agent = Agent(root, {'url': 'https://example.test'}, 'x' * 48, clock_factory=lambda: clock,
                           monotonic=lambda: self.now)
        self.addCleanup(self.agent.db.close)
        self.agent.wake = threading.Event()

    def pending(self):
        return self.agent.db.execute('SELECT id, fecha FROM eventos WHERE enviado=0').fetchall()

    def test_aviso_en_vivo_queda_en_la_cola_y_despierta_el_envio(self):
        seen = []
        def listen(device, seconds, on_event, monotonic):
            seen.append(seconds)
            on_event('77', datetime(2026, 12, 17, 7, 5, 30), 1)
            on_event('77', datetime(2026, 12, 17, 7, 5, 30), 1)  # repetido: una sola vez
        wait = self.agent.reader_cycle(listen=listen)
        self.assertEqual(seen, [30])
        self.assertEqual(wait, 0.1)
        self.assertEqual(self.pending(), [('77', '2026-12-17T07:05:30')])
        # El botón del reloj (1 = Salida) viaja también en el aviso en vivo.
        self.assertEqual(self.agent.db.execute('SELECT estado FROM eventos').fetchone(), (1,))
        self.assertTrue(self.agent.wake.is_set())
        self.assertTrue(self.agent.status['live'])
        self.device.disconnect.assert_called_once()

    def test_si_el_reloj_no_acepta_avisos_lee_cada_diez_segundos(self):
        def listen(device, seconds, on_event, monotonic):
            raise OSError('sin avisos')
        self.assertEqual(self.agent.reader_cycle(listen=listen), 0.1)
        self.assertFalse(self.agent.status['live'])
        calls = []
        self.now = 100
        self.assertEqual(self.agent.reader_cycle(listen=lambda *a: calls.append(a)), 10)
        self.assertEqual(calls, [])
        self.now = 700  # a los 10 minutos lo vuelve a intentar
        self.agent.reader_cycle(listen=lambda *a: calls.append(a))
        self.assertEqual(len(calls), 1)

    def test_aviso_invalido_se_descarta(self):
        self.agent.store_live('12a', datetime(2026, 12, 17, 7))
        self.agent.store_live('12', 'no es fecha')
        self.assertEqual(self.pending(), [])
        self.assertFalse(self.agent.wake.is_set())


class ParseEventsTest(unittest.TestCase):
    def test_tamanos_conocidos_y_desconocido_sin_colgarse(self):
        from struct import pack
        from en_vivo import parse_events
        decode = lambda raw: raw
        hexa = b'\x1a\x0c\x11\x07\x05\x1e'
        self.assertEqual(parse_events(pack('<IBB6s', 123, 1, 0, hexa), decode), [('123', hexa, 0)])
        longer = b'456'.ljust(24, b'\x00') + b'\x01\x00' + hexa
        self.assertEqual(parse_events(longer, decode), [('456', hexa, 0)])
        self.assertEqual(parse_events(longer + b'\x00' * 4, decode), [('456', hexa, 0)])
        self.assertEqual(parse_events(longer + b'\x00' * 20, decode), [('456', hexa, 0)])
        # pyzk 0.9 se queda en un bucle infinito con esto; acá se descarta.
        self.assertEqual(parse_events(b'\x00' * 40, decode), [])
