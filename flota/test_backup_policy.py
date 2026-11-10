import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest import TestCase

from .test_shared_storage import fixture
from .services.backup_policy import startup_backups, create_preupgrade, LastSaveQueue, LAST_SAVE, _safe_delete
from .services.shared_storage import DATABASE, _validate_snapshot


class BackupPolicyTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'datos'
        fixture(self.root, 'historial conservado')

    def test_retains_exactly_seven_daily_and_four_weekly_snapshots(self):
        for index in range(40):
            startup_backups(self.root, datetime(2026, 1, 1) + timedelta(days=index))
        daily = sorted((self.root / 'backups/daily').iterdir())
        weekly = sorted((self.root / 'backups/weekly').iterdir())
        self.assertEqual(len(daily), 7)
        self.assertEqual(len(weekly), 4)
        self.assertEqual(daily[-1].name, '2026-02-09')
        for entry in daily + weekly:
            _validate_snapshot(entry)
        with closing(sqlite3.connect(self.root / DATABASE)) as db:
            self.assertEqual(db.execute('SELECT value FROM flota_movement').fetchone()[0], 'historial conservado')

    def test_purge_removes_legacy_copies_only_inside_backups(self):
        legacy = self.root / 'backups/antes-legacy'
        legacy.mkdir(parents=True)
        (legacy / 'old.db').write_bytes(b'legacy')
        external = Path(self.temp.name) / 'backup-externo.db'
        external.write_bytes(b'preservar')
        startup_backups(self.root)
        self.assertFalse(legacy.exists())
        self.assertEqual(external.read_bytes(), b'preservar')
        with self.assertRaises(RuntimeError):
            _safe_delete(self.root, external)

    def test_invalid_main_database_never_triggers_legacy_purge(self):
        legacy = self.root / 'backups/old.db'
        legacy.parent.mkdir()
        legacy.write_bytes(b'preservar hasta nueva copia valida')
        (self.root / DATABASE).write_bytes(b'corrupta')
        with self.assertRaises((RuntimeError, sqlite3.DatabaseError)):
            startup_backups(self.root)
        self.assertTrue(legacy.exists())

    def test_preupgrade_is_tagged_with_previous_version_and_is_idempotent(self):
        (self.root / '.app-version').write_text('1.3.0')
        first = create_preupgrade(self.root, '1.4.0')
        second = create_preupgrade(self.root, '1.4.0')
        self.assertEqual(first, second)
        self.assertTrue(first.name.startswith('1.3.0--'))
        _validate_snapshot(first)

    def test_last_save_queue_drains_successful_writes_into_one_file(self):
        queue = LastSaveQueue(self.root)
        with closing(sqlite3.connect(self.root / DATABASE)) as db:
            db.execute("UPDATE flota_movement SET value='ultimo guardado'")
            db.commit()
        queue.schedule()
        queue.schedule()
        queue.close()
        self.assertIsNone(queue.error)
        with closing(sqlite3.connect(self.root / 'backups' / LAST_SAVE)) as db:
            self.assertEqual(db.execute('SELECT value FROM flota_movement').fetchone()[0], 'ultimo guardado')
        self.assertEqual(len(list((self.root / 'backups').glob('*.db'))), 1)

    def test_wal_source_produces_self_contained_snapshot_valid_after_repeated_checks(self):
        with closing(sqlite3.connect(self.root / DATABASE)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute("UPDATE flota_movement SET value='ultimo cambio WAL'")
            db.commit()
            snapshot = create_preupgrade(self.root, '1.4.2')
            self.assertEqual(value_for_test(snapshot), 'ultimo cambio WAL')
        for _ in range(3):
            _validate_snapshot(snapshot)
        self.assertFalse((snapshot / (DATABASE+'-wal')).exists())
        self.assertFalse((snapshot / (DATABASE+'-shm')).exists())
        with closing(sqlite3.connect(snapshot / DATABASE)) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'delete')

    def test_legacy_empty_auxiliaries_allowed_but_data_or_unknown_files_rejected(self):
        snapshot = create_preupgrade(self.root, '1.4.2')
        wal = snapshot / (DATABASE+'-wal')
        shm = snapshot / (DATABASE+'-shm')
        wal.write_bytes(b'')
        shm.write_bytes(bytes(32768))
        _validate_snapshot(snapshot)
        self.assertEqual(create_preupgrade(self.root, '1.4.2'), snapshot)
        wal.write_bytes(b'no ignorar datos')
        with self.assertRaises(RuntimeError):
            _validate_snapshot(snapshot)
        wal.write_bytes(b'')
        (snapshot / 'inesperado.txt').write_text('no permitido')
        with self.assertRaises(RuntimeError):
            _validate_snapshot(snapshot)


def value_for_test(folder):
    with closing(sqlite3.connect(folder / DATABASE)) as db:
        return db.execute('SELECT value FROM flota_movement').fetchone()[0]
