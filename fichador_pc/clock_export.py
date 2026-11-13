"""Read-only LAN snapshot retaining flags needed by the real USB DAT sample."""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import time
from datetime import datetime

from attlog import AttlogRecord, encode_attlog


def clock_time(raw):
    value = struct.unpack('<I', raw)[0]
    second = value % 60; value //= 60
    minute = value % 60; value //= 60
    hour = value % 24; value //= 24
    day = value % 31 + 1; value //= 31
    month = value % 12 + 1; value //= 12
    return datetime(value + 2000, month, day, hour, minute, second)


def decode_records(data, count, terminal='1'):
    if len(data) < 4:
        raise ValueError('Respuesta LAN incompleta')
    length = struct.unpack('<I', data[:4])[0]
    payload = data[4:]
    if length != len(payload) or (count and length % count):
        raise ValueError('El historial cambio durante la lectura; reintentar')
    if count == 0:
        if payload: raise ValueError('Recuento LAN inconsistente')
        return []
    size = length // count
    rows = []
    for start in range(0, length, size):
        chunk = payload[start:start + size]
        if size == 16:
            uid, stamp, verify, punch, reserved, work = struct.unpack('<I4sBB2sI', chunk)
            person_id = str(uid)
        elif size == 40:
            _, raw_id, verify, stamp, punch, extra = struct.unpack('<H24sB4sB8s', chunk)
            person_id = raw_id.split(b'\0')[0].decode('ascii')
            # pyzk does not define the eight extra bytes. Zero is unambiguous;
            # refuse an unknown nonzero layout instead of inventing work codes.
            if any(extra): raise ValueError('Metadatos LAN no compatibles; revisar formato del reloj')
            work = 0
        else:
            raise ValueError('Formato LAN sin metadatos suficientes para exportar DAT')
        rows.append(AttlogRecord(person_id, clock_time(stamp), (terminal, str(punch), str(verify), str(work))))
    return rows


def export_clock(device, root, serial=None):
    from zk import const
    device.read_sizes()
    count = device.records
    if count:
        data, _ = device.read_with_buffer(const.CMD_ATTLOG_RRQ)
    else:
        data = struct.pack('<I', 0)
    rows = decode_records(data, count)
    serial = serial or device.get_serialnumber().strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', serial):
        raise ValueError('Numero de serie invalido')
    content = encode_attlog(rows)
    digest = hashlib.sha256(content).hexdigest()
    folder = Path(root) / 'exportaciones'
    folder.mkdir(exist_ok=True)
    path = folder / (serial + '_attlog.dat')
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        temp = path.with_suffix('.tmp')
        temp.write_bytes(content)
        os.replace(temp, path)
    meta = {'at': time.time(), 'name': path.name, 'sha256': digest, 'count': len(rows), 'serial': serial}
    temp = folder / 'historial.tmp'
    temp.write_text(json.dumps(meta), encoding='utf-8')
    os.replace(temp, folder / 'historial.json')
    return serial
