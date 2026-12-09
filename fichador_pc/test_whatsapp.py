from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from whatsapp_schedule import Ledger, ZONE, due
from whatsapp_runtime import Sender, atomic

CONFIG={'enabled':True,'time':'18:00','phone':'5491112345678','chat':'5491187654321@s.whatsapp.net','chat_name':'Persona prueba','exe':'zapfast.exe'}


class ScheduleTest(unittest.TestCase):
    def test_weekdays_and_argentina_timezone(self):
        self.assertTrue(due(CONFIG,datetime(2026,11,13,18,0,tzinfo=ZONE)))
        self.assertFalse(due(CONFIG,datetime(2026,11,14,18,0,tzinfo=ZONE)))
        self.assertFalse(due(CONFIG,datetime(2026,11,15,18,0,tzinfo=ZONE)))
        self.assertFalse(due(CONFIG,datetime(2026,11,16,17,59,tzinfo=ZONE)))
        self.assertTrue(due(CONFIG,datetime(2026,11,16,21,0,tzinfo=timezone.utc)))
        self.assertFalse(due({**CONFIG,'enabled':False},datetime(2026,11,16,21,0,tzinfo=ZONE)))

    def test_two_connections_share_one_daily_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            one,two=Ledger(Path(tmp)/'jobs.sqlite3'),Ledger(Path(tmp)/'jobs.sqlite3')
            try:
                a=one.reserve('2026-11-13','Santiago',CONFIG)
                b=two.reserve('2026-11-13','Garita',CONFIG)
                self.assertEqual(a['id'],b['id'])
                self.assertEqual(one.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],1)
                one.update(a['id'],'uncertain')
                self.assertEqual(two.retry_safe('2026-11-13','Garita',CONFIG)['id'],a['id'])
            finally:one.db.close();two.db.close()


class SenderTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'shared';self.user=Path(self.temp.name)/'Santiago'
        for directory in [self.root/'whatsapp',self.root/'exportaciones',self.user]:directory.mkdir(parents=True)
        self.patch=patch('whatsapp_runtime.user_root',lambda:self.user);self.patch.start();self.addCleanup(self.patch.stop)
        self.now=datetime(2026,11,13,19,0,tzinfo=ZONE)
        self.launcher=Mock()
        self.sender=Sender(self.root,now=lambda:self.now,launcher=self.launcher)
        self.addCleanup(self.sender.ledger.db.close)
        atomic(self.root/'whatsapp/config.json',CONFIG)
        self.raw=b'           123\t2026-11-13 07:30:00\t1\t0\t15\t0\r\n'
        self.refresh_export()
        self.status={'bridge':1,'locked':False,'accounts':[{'id':'1','phone':CONFIG['phone'],'connected':True,'needs_link':False,'chats':[{'id':CONFIG['chat'],'name':'Persona prueba'}]}]}
        self.fresh=patch('whatsapp_runtime.fresh_status',lambda:self.status);self.fresh.start();self.addCleanup(self.fresh.stop)

    def test_archive_writer_keeps_zapfast_open_hidden(self):
        self.fresh.stop()
        with patch('whatsapp_runtime.fresh_status',lambda:None), patch.object(Sender,'archive_writer',return_value=True):
            self.sender.keep_archive(True)
            self.sender.keep_archive(True)  # no relanza antes de un minuto
        self.launcher.assert_called_once_with(self.root/'app'/'ZapFast-Futuro'/'zapfast.exe', hidden=True)
        self.fresh.start()

    def test_archive_not_launched_for_other_users_or_when_running(self):
        with patch.object(Sender,'archive_writer',return_value=True):
            self.sender.keep_archive(True)  # ZapFast ya responde
        self.fresh.stop()
        with patch('whatsapp_runtime.fresh_status',lambda:None), patch.object(Sender,'archive_writer',return_value=False):
            self.sender.keep_archive(True)
        with patch('whatsapp_runtime.fresh_status',lambda:None), patch.object(Sender,'archive_writer',return_value=True):
            self.sender.keep_archive(False)  # sesión bloqueada o desconectada
        self.fresh.start()
        self.launcher.assert_not_called()

    def test_archive_writer_requires_listed_sid(self):
        with tempfile.TemporaryDirectory() as data, patch.dict('os.environ',{'ProgramData':data}):
            self.assertFalse(self.sender.archive_writer())
            atomic(Path(data)/'FuturoArchivo'/'config.json',{'version':1,'reader_sid':'S-1-5-21-1','writer_sids':['S-1-5-21-1']})
            with patch('archivo_seguridad.current_sid',return_value='S-1-5-21-1'):
                self.assertTrue(self.sender.archive_writer())
            with patch('archivo_seguridad.current_sid',return_value='S-1-5-21-2'):
                self.assertFalse(self.sender.archive_writer())

    def refresh_export(self):
        name='TEST_attlog.dat';(self.root/'exportaciones'/name).write_bytes(self.raw)
        atomic(self.root/'exportaciones/historial.json',{'at':time.time(),'name':name,'sha256':hashlib.sha256(self.raw).hexdigest(),'count':1})

    def result(self,status,message=None):
        row=self.sender.ledger.get('2026-11-13')
        atomic(self.user/'zapfast-bridge/results'/(row['id']+'.json'),{'id':row['id'],'status':status,'message_id':message,'code':'fixture'})
        return row

    def test_queues_complete_file_once_and_waits_for_server_ack(self):
        self.sender.tick()
        row=self.sender.ledger.get('2026-11-13')
        self.assertEqual(row['status'],'dispatching')
        request=json.loads((self.user/'zapfast-bridge/inbox'/(row['id']+'.json')).read_text())
        self.assertEqual(Path(request['file']).read_bytes(),self.raw)
        self.assertEqual(request['chat'],CONFIG['chat'])
        self.assertEqual(datetime.fromtimestamp(request['expires_at'],ZONE).weekday(),5)
        self.sender.tick()
        self.assertEqual(self.sender.ledger.get('2026-11-13')['id'],row['id'])
        self.result('sent','MESSAGE123')
        self.sender.tick();self.sender.tick()
        self.assertEqual(self.sender.ledger.get('2026-11-13')['status'],'sent')

    def test_no_link_requests_qr_and_does_not_reserve_or_send(self):
        self.status['accounts'][0].update(connected=False,needs_link=True,phone='')
        self.sender.tick()
        self.assertIn('QR',self.sender.state['alert'])
        self.assertIsNone(self.sender.ledger.get('2026-11-13'))

    def test_network_disconnect_does_not_claim_a_lost_login(self):
        self.status['accounts'][0].update(connected=False,needs_link=False)
        self.sender.tick()
        self.assertNotIn('QR',self.sender.state['alert'])
        self.assertIsNone(self.sender.ledger.get('2026-11-13'))

    def test_closed_app_is_launched_once_while_starting(self):
        self.status=None
        self.sender.tick();self.sender.tick()
        self.launcher.assert_called_once_with(self.sender.root / 'app' / 'ZapFast-Futuro' / 'zapfast.exe')

    def test_launcher_ignores_exe_from_shared_config(self):
        # whatsapp/ es editable por cualquier usuario: no debe decidir qué se ejecuta.
        atomic(self.root/'whatsapp/config.json',dict(CONFIG,exe=str(self.user/'otro'/'zapfast.exe')))
        self.status=None
        self.sender.tick()
        self.launcher.assert_called_once_with(self.root/'app'/'ZapFast-Futuro'/'zapfast.exe')

    def test_uncertain_send_never_retries_automatically(self):
        self.sender.tick();row=self.result('uncertain','MESSAGE123')
        self.sender.tick();self.sender.tick()
        self.assertEqual(self.sender.ledger.get('2026-11-13')['id'],row['id'])
        self.assertEqual(self.sender.ledger.get('2026-11-13')['status'],'uncertain')
        self.assertTrue(self.sender.state['alert'])

    def test_sent_without_message_id_is_not_accepted(self):
        self.sender.tick();self.result('sent')
        self.sender.tick()
        self.assertEqual(self.sender.ledger.get('2026-11-13')['status'],'dispatching')

    def test_stale_lan_export_is_not_sent(self):
        meta=json.loads((self.root/'exportaciones/historial.json').read_text());meta['at']=time.time()-120
        atomic(self.root/'exportaciones/historial.json',meta)
        with self.assertRaises(ValueError):self.sender.tick()
        self.assertIsNone(self.sender.ledger.get('2026-11-13'))

    def test_weekend_never_opens_app_or_queues_file(self):
        self.now=datetime(2026,11,14,19,0,tzinfo=ZONE);self.status=None
        self.sender.tick();self.launcher.assert_not_called()
        self.assertIsNone(self.sender.ledger.get('2026-11-14'))

    def test_second_user_cannot_duplicate_inflight_daily_send(self):
        self.sender.tick()
        other_user=self.user.with_name('Garita');other_user.mkdir()
        with patch('whatsapp_runtime.user_root',lambda:other_user):
            other=Sender(self.root,now=lambda:self.now,launcher=Mock())
            try:
                other.tick()
                self.assertFalse((other_user/'zapfast-bridge/inbox').exists())
                self.assertEqual(other.ledger.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],1)
            finally:other.ledger.db.close()
