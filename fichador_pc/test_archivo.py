import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from archivo_boveda import Vault, encoded, message_key
from archivo_seguridad import crypt, current_sid, require_reader
from archivo_recolector import collect_once


@unittest.skipUnless(os.name == 'nt', 'Windows DPAPI')
class VaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.vault = Vault(self.root / 'archive.sqlite3'); self.addCleanup(self.vault.close)
        self.event = dict(v=1, kind='message', account='123', chat='chat@lid', id='fixture', deleted='', raw='fixture-raw', chat_name='Conversación de prueba',
            message=dict(id='fixture', chat='chat@lid', sender='remitente', timestamp=100, content={'kind':'text','text':'mensaje de prueba privado','preview':None}, from_me=False))

    def send(self, event=None):
        self.vault.ingest(encoded(self.event if event is None else event))

    def test_deleted_for_everyone_preserves_original_before_and_after_reordering(self):
        deleted = copy.deepcopy(self.event); deleted['message']['content']={'kind':'revoked'}; deleted['deleted']='everyone'
        for order in ((self.event,deleted),(deleted,self.event)):
            self.vault.db.execute('DELETE FROM receipts'); self.vault.db.execute('DELETE FROM messages');self.vault.db.commit()
            for event in order:self.send(event)
            row = self.vault.rows()[0]
            self.assertEqual(row['message']['content'], self.event['message']['content'])
            self.assertEqual(row['deleted'], 'everyone')

    def test_own_phone_deletion_keeps_copy_and_original_raw(self):
        self.send(); event=copy.deepcopy(self.event);event['deleted']='local';event.pop('raw');self.send(event)
        row=self.vault.rows()[0];self.assertEqual(row['deleted'],'local');self.assertEqual(row['message']['_capture_raw'],'fixture-raw')

    def test_repeat_and_two_sources_deduplicate(self):
        self.send();self.send();self.send(copy.deepcopy(self.event))
        self.assertEqual(len(self.vault.rows()),1)
        self.assertEqual(self.vault.db.execute('SELECT count(*) FROM receipts').fetchone()[0],1)

    def test_same_message_id_in_two_chats_keeps_both_messages_and_files(self):
        import base64
        other=copy.deepcopy(self.event);other['chat']='other@lid';other['message']['chat']='other@lid'
        other['message']['content']['text']='Otro mensaje independiente'
        self.send();self.send(other)
        rows={row['chat']:row for row in self.vault.rows()}
        self.assertEqual(len(rows),2)
        for chat,data in (('chat@lid',b'first'),('other@lid',b'second')):
            digest=hashlib.sha256(data).hexdigest()
            self.send(dict(v=1,kind='chunk',account='123',chat=chat,id='fixture',digest=digest,
                part=0,parts=1,name='fixture.dat',mime='application/octet-stream',data=base64.b64encode(data).decode()))
            self.assertEqual(self.vault.attachments(rows[chat]['id'])[0][0],digest)

    def test_ciphertext_does_not_expose_text_and_detects_tampering(self):
        blob=encoded(self.event);self.assertNotIn(b'mensaje de prueba',blob)
        bad=bytearray(blob);bad[-1]^=1
        with self.assertRaises(OSError):self.vault.ingest(bytes(bad))
        self.send();self.vault.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.assertNotIn(b'mensaje de prueba',(self.root/'archive.sqlite3').read_bytes())

    def test_santiago_gate_uses_real_sid_not_username_environment(self):
        sid=current_sid();require_reader({'reader_sid':sid})
        with patch.dict(os.environ,{'USERNAME':'Santiago'}), self.assertRaises(PermissionError):
            require_reader({'reader_sid':'S-1-5-21-999-999-999-1001'})

    def test_chunk_reassembly_and_corruption_never_publishes_partial_export(self):
        import base64
        raw=b'fixture attachment\x00'*100
        digest=hashlib.sha256(raw).hexdigest();key=message_key('123','chat@lid','fixture')
        self.send()
        for index,data in ((1,raw[400:]),(0,raw[:400])):
            event=dict(v=1,kind='chunk',account='123',chat='chat@lid',id='fixture',digest=digest,part=index,parts=2,name='prueba.dat',mime='application/octet-stream',data=base64.b64encode(data).decode())
            self.send(event)
            if index==1:
                with self.assertRaises(ValueError):self.vault.export(digest,self.root/'incomplete.dat')
                self.assertFalse((self.root/'incomplete.dat').exists())
        self.vault.export(digest,self.root/'complete.dat');self.assertEqual((self.root/'complete.dat').read_bytes(),raw)
        self.assertEqual(self.vault.attachments(key)[0][2:],(2,2))
        self.vault.db.execute('UPDATE chunks SET data=? WHERE part=0',(crypt(b'tampered'),));self.vault.db.commit()
        with self.assertRaises(ValueError):self.vault.export(digest,self.root/'corrupt.dat')
        self.assertFalse((self.root/'corrupt.dat').exists())

    def test_collector_commits_before_removing_spool_and_retains_invalid_input(self):
        profile=self.root/'profile';spool=profile/'AppData/Local/FuturoArchivo/pendientes';spool.mkdir(parents=True)
        (spool/'good.fva').write_bytes(encoded(self.event));(spool/'invalid.fva').write_bytes(b'invalid')
        self.assertEqual(collect_once(self.vault,[profile]),(1,1));self.assertFalse((spool/'good.fva').exists());self.assertTrue((spool/'invalid.fva').exists())
        self.assertEqual(collect_once(self.vault,[profile]),(0,1));self.assertEqual(len(self.vault.rows()),1)

    def test_invalid_records_are_atomic(self):
        for invalid in ({}, {'v':1,'kind':'execute','account':'123','id':'x'},
                        {'v':1,'kind':'chunk','account':'123','id':'x','digest':'../bad'},
                        {'v':1,'kind':'message','account':'123','id':'x','message':None}):
            with self.assertRaises((ValueError,TypeError,KeyError)):self.send(invalid)
        self.assertEqual(len(self.vault.rows()),0)

    def test_reader_can_search_and_filter_deleted_without_modifying_original(self):
        self.send();deleted=copy.deepcopy(self.event);deleted['deleted']='local';self.send(deleted)
        self.assertEqual(len(self.vault.rows('privado',True)),1)
        self.assertEqual(self.vault.rows('no existe'),[])

    def test_large_attachment_export_uses_bounded_python_memory(self):
        import base64
        import tracemalloc
        raw=b'xY0P'*(3*1024*1024)
        digest=hashlib.sha256(raw).hexdigest();self.send()
        step=512*1024;parts=len(raw)//step
        for part in range(parts):
            self.send(dict(v=1,kind='chunk',account='123',chat='chat@lid',id='fixture',digest=digest,
                part=part,parts=parts,name='large.dat',mime='application/octet-stream',
                data=base64.b64encode(raw[part*step:(part+1)*step]).decode()))
        target=self.root/'large.dat'
        tracemalloc.start()
        try:
            self.vault.export(digest,target)
            peak=tracemalloc.get_traced_memory()[1]
        finally:tracemalloc.stop()
        self.assertLess(peak,6*1024*1024)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(),digest)


class RecolectorTests(unittest.TestCase):
    def test_disabled_without_config(self):
        from archivo_recolector import enabled
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(enabled(Path(folder)))
            (Path(folder) / 'config.json').write_text('{}')
            self.assertTrue(enabled(Path(folder)))

    def test_rejects_invalid_config(self):
        from archivo_recolector import load_config
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'config.json').write_text(json.dumps({'version': 1, 'reader_sid': 'Santiago'}))
            with self.assertRaises(ValueError):
                load_config(Path(folder))

    def test_symlinked_spool_entry_is_not_followed(self):
        from archivo_recolector import collect_once
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); spool = root / 'perfil/AppData/Local/FuturoArchivo/pendientes'; spool.mkdir(parents=True)
            secret = root / 'secreto.txt'; secret.write_text('no leer')
            try:
                (spool / 'x.fva').symlink_to(secret)
            except (OSError, NotImplementedError):
                self.skipTest('Sin permisos para enlaces simbólicos')
            class Fake:
                def ingest(self, blob): raise AssertionError('no debe leer el destino del enlace')
            self.assertEqual(collect_once(Fake(), [root / 'perfil']), (0, 1))
            self.assertTrue(secret.exists())


if __name__ == '__main__':
    unittest.main()
