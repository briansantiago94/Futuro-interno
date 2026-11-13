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

    def test_waits_five_minutes_and_only_sends_new(self):
        for t in range(0,301,10):
            self.clock_time=t
            self.agent.step()
            if t<300:self.assertEqual(self.sent,[])
        self.assertEqual(len(self.sent),1)
        self.clock_time=600;self.agent.step()
        self.assertEqual(len(self.sent),1)
        self.device.get_attendance.return_value.append(SimpleNamespace(user_id='123',timestamp=datetime(2026,11,13,16)))
        self.clock_time=900;self.agent.step()
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.sent[1]['fichadas'][0]['fecha_hora'],'2026-11-13T16:00:00')

    def test_retries_after_timeout_and_clock_error(self):
        self.agent.read_clock()
        self.agent.sender=Mock(side_effect=TimeoutError)
        self.clock_time=300;self.agent.step()
        self.assertEqual(self.agent.db.execute('SELECT enviado FROM eventos').fetchone()[0],0)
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


if __name__=='__main__':unittest.main()
