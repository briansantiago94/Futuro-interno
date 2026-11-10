"""Revisión transaccional común: los disparadores incluyen escrituras desde otros procesos."""
import re
from django.core import signing

FIELD = '_futuro_revision'


def install_revision_tracking(connection):
    with connection.cursor() as cursor:
        cursor.execute('CREATE TABLE IF NOT EXISTS futuro_shared_revision (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)')
        cursor.execute('INSERT OR IGNORE INTO futuro_shared_revision VALUES(1,0)')
        tables = [row[0] for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND (name LIKE 'flota_%' OR name LIKE 'auth_%')")]
        for table in tables:
            if not re.fullmatch(r'[A-Za-z0-9_]+', table):
                continue
            for operation in ('INSERT', 'UPDATE', 'DELETE'):
                cursor.execute(f'CREATE TRIGGER IF NOT EXISTS "revision_{table}_{operation}" AFTER {operation} ON "{table}" BEGIN UPDATE futuro_shared_revision SET revision=revision+1 WHERE id=1; END')


def revision(connection):
    with connection.cursor() as cursor:
        return cursor.execute('SELECT revision FROM futuro_shared_revision WHERE id=1').fetchone()[0]


def token(value):
    return signing.dumps({'revision': value}, salt='futuro.shared-revision')


def matches(value, expected):
    try:
        return signing.loads(value, salt='futuro.shared-revision')['revision'] == expected
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return False


def inject_token(html, value):
    signed = token(value)
    hidden = f'<input type="hidden" name="{FIELD}" value="{signed}">'
    # Cubrir formularios de páginas completas y fragmentos AJAX por igual.
    html = re.sub(r'(<form\b[^>]*>)', lambda match: match[1] + hidden, html, flags=re.I)
    return re.sub(r'(<head\b[^>]*>)', lambda match: match[1] + f'<meta name="futuro-revision" content="{signed}">', html, count=1, flags=re.I)
