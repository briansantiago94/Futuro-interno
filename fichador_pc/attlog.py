"""Lossless codec for the six-column USB sample, without guessing LAN flags."""
from dataclasses import dataclass
from datetime import datetime
import re


@dataclass(frozen=True)
class AttlogRecord:
    person_id: str
    timestamp: datetime
    # Preserve these verbatim until their LAN equivalents have been verified.
    fields: tuple[str, str, str, str]


def validate(record):
    if not isinstance(record.person_id, str) or not re.fullmatch(r'[0-9]{1,12}', record.person_id):
        raise ValueError('ID de fichador inválido')
    if not isinstance(record.timestamp, datetime) or record.timestamp.tzinfo is not None or record.timestamp.microsecond:
        raise ValueError('Se requiere hora local del reloj con precisión de segundos')
    if len(record.fields) != 4 or any(not isinstance(v, str) or not re.fullmatch(r'[0-9]{1,10}', v) for v in record.fields):
        raise ValueError('Columnas adicionales inválidas')


def decode_attlog(data):
    if not isinstance(data, bytes):
        raise TypeError('Se requieren bytes del archivo DAT')
    try:
        text = data.decode('ascii')
    except UnicodeError as exc:
        raise ValueError('El archivo no usa el formato ASCII observado') from exc
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        parts = line.split('\t')
        try:
            if len(parts) != 6:
                raise ValueError
            person_id = parts[0].strip()
            if len(parts[0]) != 14 or parts[0] != person_id.rjust(14):
                raise ValueError
            if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}', parts[1]):
                raise ValueError
            record = AttlogRecord(person_id, datetime.strptime(parts[1], '%Y-%m-%d %H:%M:%S'), tuple(parts[2:]))
            validate(record)
        except (TypeError, ValueError) as exc:
            # Do not expose employee identifiers in diagnostic errors.
            raise ValueError('Formato DAT inválido en línea ' + str(number)) from exc
        records.append(record)
    return records


def encode_attlog(records):
    lines = []
    for record in records:
        validate(record)
        stamp = record.timestamp.isoformat(sep=' ', timespec='seconds')
        lines.append('\t'.join((record.person_id.rjust(14), stamp, *record.fields)) + '\r\n')
    return ''.join(lines).encode('ascii')
