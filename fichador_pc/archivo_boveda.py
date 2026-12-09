"""Append-preserving encrypted archive, independent from ZapFast's database."""
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from archivo_seguridad import crypt, require_reader

MAX_EVENT = 32 * 1024 * 1024
SCHEMA = '''
CREATE TABLE IF NOT EXISTS receipts(hash TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, account BLOB, chat BLOB,
 name BLOB, stamp INTEGER, content BLOB, deleted TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS files(message_id TEXT, digest TEXT, name BLOB, mime BLOB,
 parts INTEGER, PRIMARY KEY(message_id,digest));
CREATE TABLE IF NOT EXISTS chunks(digest TEXT, part INTEGER, data BLOB,
 PRIMARY KEY(digest,part));
CREATE TABLE IF NOT EXISTS errors(message_id TEXT PRIMARY KEY, at INTEGER);
'''


def encoded(value):
    return crypt(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode())


def decoded(value):
    return json.loads(crypt(value, decrypt=True))


def message_key(account, chat, message):
    return hashlib.sha256(json.dumps((account,chat,message),ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


class Vault:
    def __init__(self, path, reader_config=None):
        if reader_config is not None:
            require_reader(reader_config)
        self.db = sqlite3.connect(path, timeout=15)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def ingest(self, blob):
        if not 1 <= len(blob) <= MAX_EVENT:
            raise ValueError('Tamaño de evento inválido')
        plain = crypt(blob, decrypt=True)
        event = json.loads(plain)
        if not isinstance(event, dict) or event.get('v') != 1:
            raise ValueError('Evento inválido')
        account, identity, chat = event.get('account'), event.get('id'), event.get('chat')
        if not all(isinstance(x, str) and 0 < len(x) <= 200 for x in (account, identity, chat)):
            raise ValueError('Identidad inválida')
        key = message_key(account, chat, identity)
        receipt = hashlib.sha256(plain).hexdigest()
        with self.db:
            if self.db.execute('SELECT 1 FROM receipts WHERE hash=?', (receipt,)).fetchone():
                return
            kind = event.get('kind')
            if kind == 'message':
                message = event.get('message')
                if not isinstance(message, dict) or message.get('id') != identity:
                    raise ValueError('Mensaje inválido')
                stamp = message.get('timestamp')
                if message.get('chat') != chat or type(stamp) is not int:
                    raise ValueError('Conversación inválida')
                old = self.db.execute('SELECT content,deleted FROM messages WHERE id=?', (key,)).fetchone()
                if isinstance(event.get('raw'), str):
                    message['_capture_raw'] = event['raw']
                elif old:
                    previous_raw = decoded(old[0]).get('_capture_raw')
                    if previous_raw:
                        message['_capture_raw'] = previous_raw
                content = message.get('content')
                revoked = content == 'Revoked' or (isinstance(content, dict) and (content.get('kind') == 'revoked' or 'Revoked' in content))
                reason = event.get('deleted', '')
                if reason not in ('', 'everyone', 'local'):
                    raise ValueError('Tipo de borrado inválido')
                # A tombstone can never overwrite the original message.
                saved = old[0] if old and revoked else encoded(message)
                deleted = reason or ('everyone' if revoked else '') or (old[1] if old else '')
                self.db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?) '
                    'ON CONFLICT(id) DO UPDATE SET content=excluded.content, '
                    'deleted=excluded.deleted, name=excluded.name',
                    (key, encoded(account), encoded(chat), encoded(event.get('chat_name') or message.get('sender_name') or chat),
                     stamp, saved, deleted))
            elif kind == 'chunk':
                digest, part, parts = event.get('digest'), event.get('part'), event.get('parts')
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                    raise ValueError('Huella inválida')
                if type(part) is not int or type(parts) is not int or not 0 <= part < parts <= 100000:
                    raise ValueError('Fragmento inválido')
                data = base64.b64decode(event.get('data', ''), validate=True)
                if len(data) > 512 * 1024:
                    raise ValueError('Fragmento demasiado grande')
                name, mime = event.get('name'), event.get('mime')
                if not isinstance(name, str) or not isinstance(mime, str) or len(name) > 512 or len(mime) > 200:
                    raise ValueError('Adjunto inválido')
                self.db.execute('INSERT OR IGNORE INTO files VALUES(?,?,?,?,?)',
                    (key, digest, encoded(name), encoded(mime), parts))
                self.db.execute('INSERT OR IGNORE INTO chunks VALUES(?,?,?)', (digest, part, crypt(data)))
                self.db.execute('DELETE FROM errors WHERE message_id=?', (key,))
            elif kind == 'media_error':
                self.db.execute('INSERT INTO errors VALUES(?,?) ON CONFLICT(message_id) DO UPDATE SET at=excluded.at', (key, int(time.time())))
            else:
                raise ValueError('Operación no permitida')
            self.db.execute('INSERT INTO receipts VALUES(?)', (receipt,))

    def rows(self, needle='', deleted_only=False):
        result = []
        for key, account, chat, name, stamp, content, deleted in self.db.execute(
                'SELECT * FROM messages ORDER BY stamp,id'):
            message = decoded(content)
            row = dict(id=key, account=decoded(account), chat=decoded(chat), name=decoded(name),
                       stamp=stamp, message=message, deleted=deleted)
            if deleted_only and not deleted:
                continue
            if needle.casefold() not in json.dumps(row, ensure_ascii=False).casefold():
                continue
            result.append(row)
        return result

    def attachments(self, key):
        return [(digest, decoded(name), parts,
                 self.db.execute('SELECT count(*) FROM chunks WHERE digest=?', (digest,)).fetchone()[0])
                for digest, name, parts in self.db.execute('SELECT digest,name,parts FROM files WHERE message_id=?', (key,))]

    def export(self, digest, target):
        total = self.db.execute('SELECT parts FROM files WHERE digest=? LIMIT 1', (digest,)).fetchone()
        if not total:
            raise ValueError('Adjunto no encontrado')
        parts = [r[0] for r in self.db.execute('SELECT part FROM chunks WHERE digest=? ORDER BY part', (digest,))]
        if parts != list(range(total[0])):
            raise ValueError('El adjunto todavía está pendiente de recepción completa')
        # A sibling temporary file ensures a partial export is never presented as complete.
        import tempfile
        target = Path(target)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            temp = Path(out.name)
            check = hashlib.sha256()
            try:
                for _, data in self.db.execute('SELECT part,data FROM chunks WHERE digest=? ORDER BY part', (digest,)):
                    raw = crypt(data, decrypt=True); check.update(raw); out.write(raw)
                out.flush()
                if check.hexdigest() != digest:
                    raise ValueError('El adjunto no pasó la validación de integridad')
                import os
                os.fsync(out.fileno())
            except BaseException:
                out.close(); temp.unlink(missing_ok=True); raise
        temp.replace(target)
