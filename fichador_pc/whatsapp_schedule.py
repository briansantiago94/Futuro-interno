"""Shared daily dispatch ledger. An uncertain send never silently resends."""
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import uuid
import time
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('America/Argentina/Buenos_Aires')


def validate_config(config):
    if not isinstance(config, dict): raise ValueError('Configuracion invalida')
    hour = config.get('time', '')
    if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', hour): raise ValueError('Hora invalida')
    if not re.fullmatch(r'[0-9]{6,20}', config.get('phone', '')): raise ValueError('Cuenta invalida')
    if not re.fullmatch(r'[0-9]+@(?:s\.whatsapp\.net|lid)', config.get('chat', '')): raise ValueError('Chat invalido')
    if type(config.get('enabled')) is not bool: raise ValueError('Estado invalido')
    return config


def due(config, now):
    validate_config(config)
    now = now.astimezone(ZONE)
    return config['enabled'] and now.weekday() < 5 and now.strftime('%H:%M') >= config['time']


class Ledger:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.execute('CREATE TABLE IF NOT EXISTS jobs (day TEXT PRIMARY KEY, id TEXT UNIQUE, owner TEXT, config TEXT, status TEXT, code TEXT DEFAULT "", message TEXT DEFAULT "", created REAL NOT NULL)')
        self.db.commit()

    def reserve(self, day, owner, config):
        ident = day + '-' + uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO jobs(day,id,owner,config,status,created) VALUES (?,?,?,?,?,?)',
                (day, ident, owner, json.dumps(config, sort_keys=True), 'reserved',time.time()))
        return self.get(day)

    def get(self, day):
        self.db.row_factory = sqlite3.Row
        row = self.db.execute('SELECT * FROM jobs WHERE day=?', (day,)).fetchone()
        return dict(row) if row else None

    def update(self, ident, status, code='', message=''):
        with self.db:
            self.db.execute('UPDATE jobs SET status=?,code=?,message=? WHERE id=?', (status, code, message, ident))

    def retry_safe(self, day, owner, config):
        with self.db:
            self.db.execute("DELETE FROM jobs WHERE day=? AND status='failed_before_send'", (day,))
        return self.reserve(day, owner, config)
