import json
import os
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo

from django.db import DatabaseError
from django.conf import settings
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .attendance_import import import_attendance_punches
from .models import AttendanceDay, AttendanceImport, AttendancePunch, FichadorSync, StaffMember


@override_settings(ROOT_URLCONF='cloud.urls' if 'cloud' in settings.INSTALLED_APPS else 'flota.urls', APP_ORIGIN='https://testserver')
class FichadorTest(TestCase):
    def setUp(self):
        self.token = 'x' * 48
        self.env = patch.dict(os.environ, {'FICHADOR_TOKEN': self.token})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = Client(enforce_csrf_checks=True)
        self.payload = {'fichadas': [{'id': '123', 'fecha_hora': '2026-11-13T07:30:00'}]}

    def send(self, payload=..., token=None, **kwargs):
        return self.client.post('/api/fichador/fichadas', json.dumps(self.payload if payload is ... else payload),
            content_type='application/json', secure=kwargs.pop('secure', True),
            HTTP_AUTHORIZATION='Bearer ' + (self.token if token is None else token), **kwargs)

    def test_receive_and_retry_no_extra_import(self):
        StaffMember.objects.create(dni='123', full_name='Prueba')
        a, b = self.send(), self.send()
        self.assertEqual(a.status_code, 200)
        self.assertEqual(a.json(), {'parsed': 1, 'imported': 1, 'duplicates': 0, 'skipped': 0, 'unknown_people': 0,
                                    'out_of_range': 0})
        self.assertEqual(b.json()['duplicates'], 1)
        self.assertEqual(AttendancePunch.objects.count(), 1)
        self.assertEqual(AttendanceImport.objects.count(), 1)
        self.assertEqual(AttendanceDay.objects.count(), 1)
        self.assertEqual(FichadorSync.objects.get().total_imported, 1)

    def test_deleted_punch_never_comes_back(self):
        from .attendance_import import delete_punch
        from .models import DeletedPunch
        StaffMember.objects.create(dni='123', full_name='Prueba')
        self.assertEqual(self.send().json()['imported'], 1)
        delete_punch(AttendancePunch.objects.get(), 'Encargado')
        self.assertEqual(DeletedPunch.objects.count(), 1)
        self.assertEqual(AttendanceDay.objects.count(), 0)
        # La PC la vuelve a mandar (envío manual): figura como existente y no se carga.
        self.assertEqual(self.send(HTTP_X_FICHADOR_CHECK='1').json()['existing'], [0])
        again = self.send().json()
        self.assertEqual((again['imported'], again['duplicates']), (0, 1))
        self.assertEqual(AttendancePunch.objects.count(), 0)

    def test_check_returns_exact_matches_without_writing(self):
        self.assertEqual(self.send().status_code, 200)
        payload = {'fichadas': self.payload['fichadas'] + [{'id': '456', 'fecha_hora': '2026-11-13T16:00:00'}]}
        before = FichadorSync.objects.values().get(pk=1)
        result = self.send(payload, HTTP_X_FICHADOR_CHECK='1')
        self.assertEqual(result.json(), {'parsed': 2, 'existing': [0], 'missing': [1]})
        self.assertEqual(AttendancePunch.objects.count(), 1)
        self.assertEqual(FichadorSync.objects.values().get(pk=1), before)
        self.assertEqual(self.send(payload, token='bad', HTTP_X_FICHADOR_CHECK='1').status_code, 401)

    def test_check_empty_database_creates_no_sync_or_import(self):
        self.assertEqual(self.send(HTTP_X_FICHADOR_CHECK='1').json(), {'parsed': 1, 'existing': [], 'missing': [0]})
        self.assertFalse(AttendancePunch.objects.exists())
        self.assertFalse(AttendanceImport.objects.exists())
        self.assertFalse(FichadorSync.objects.exists())

    def test_auth_and_disabled(self):
        self.assertEqual(self.send(token='wrong').status_code, 401)
        with patch.dict(os.environ, {'FICHADOR_TOKEN': ''}):
            self.assertEqual(self.send().status_code, 401)
        self.assertFalse(AttendancePunch.objects.exists())

    def test_https_required(self):
        self.assertEqual(self.send(secure=False).status_code, 400)

    def test_invalid_batch_atomic(self):
        invalid = [None, [], {}, {'fichadas': []}, {'fichadas': [None]}, {'fichadas': ['a']},
            {'fichadas': [{'id': 123, 'fecha_hora': '2026-11-13T07:30:00'}]},
            {'fichadas': [{'id': 'abc', 'fecha_hora': '2026-11-13T07:30:00'}]},
            {'fichadas': [{'id': '123', 'fecha_hora': '2026-02-30T07:30:00'}]},
            {'fichadas': [{'id': '123', 'fecha_hora': '2026-11-13T07:30:00Z'}]},
            {'fichadas': self.payload['fichadas'] * 501}]
        for payload in invalid:
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(self.send(payload).status_code, 400)
        mixed = {'fichadas': self.payload['fichadas'] + [{'id': 'abc', 'fecha_hora': 'bad'}]}
        self.assertEqual(self.send(mixed).status_code, 400)
        self.assertFalse(AttendanceImport.objects.exists())

    def test_clock_button_is_optional_and_stored(self):
        payload = {'fichadas': [{'id': '123', 'fecha_hora': '2026-11-13T07:30:00', 'estado': 0},
                                {'id': '123', 'fecha_hora': '2026-11-13T16:00:00', 'estado': 1},
                                {'id': '123', 'fecha_hora': '2026-11-14T07:30:00', 'estado': 255},
                                {'id': '123', 'fecha_hora': '2026-11-14T16:00:00'}]}
        self.assertEqual(self.send(payload).json()['imported'], 4)
        self.assertEqual(list(AttendancePunch.objects.order_by('punched_at').values_list('device_state', flat=True)),
                         ['entry', 'exit', '', ''])
        for bad in ('0', True, -1, 256, None):
            with self.subTest(estado=bad):
                item = {'id': '123', 'fecha_hora': '2026-11-15T07:30:00', 'estado': bad}
                self.assertEqual(self.send({'fichadas': [item]}).status_code, 400)
        extra = {'id': '123', 'fecha_hora': '2026-11-15T07:30:00', 'otro': 1}
        self.assertEqual(self.send({'fichadas': [extra]}).status_code, 400)

    def test_bad_json_and_size_and_method(self):
        headers = {'HTTP_AUTHORIZATION': 'Bearer ' + self.token}
        for raw in [b'{', b'\xff', b'null']:
            self.assertEqual(self.client.post('/api/fichador/fichadas', raw, content_type='application/json', secure=True, **headers).status_code, 400)
        self.assertEqual(self.client.post('/api/fichador/fichadas', b'x'*100001, content_type='application/json', secure=True, **headers).status_code, 413)
        self.assertEqual(self.client.get('/api/fichador/fichadas', secure=True).status_code, 405)
        self.assertEqual(self.client.post('/api/fichador/fichadas', b'x', content_type='text/plain', secure=True, **headers).status_code, 415)

    def test_in_batch_duplicates_and_unknown_ids(self):
        result = self.send({'fichadas': self.payload['fichadas'] * 3}).json()
        self.assertEqual((result['imported'], result['duplicates'], result['unknown_people']), (1, 2, 1))
        self.assertIsNone(AttendancePunch.objects.get().staff_member)

    def test_timezone_independent_of_active_timezone(self):
        with timezone.override('UTC'):
            self.assertEqual(self.send().status_code, 200)
        self.assertEqual(AttendancePunch.objects.get().punched_at.hour, 10)

    def test_rollback_then_retry(self):
        with patch('flota.attendance_import.rebuild_attendance_days_for_dni', side_effect=DatabaseError('test')):
            self.assertEqual(self.send().status_code, 503)
        self.assertFalse(AttendancePunch.objects.exists())
        self.assertFalse(AttendanceImport.objects.exists())
        self.assertFalse(FichadorSync.objects.exists())
        self.assertEqual(self.send().json()['imported'], 1)

    def test_accumulates_daily_import_and_manual_duplicates(self):
        manual = AttendanceImport.objects.create(original_name='manual.txt')
        import_attendance_punches(manual, b'123\t2026-11-13 07:30:00\n')
        self.assertEqual(self.send().json()['duplicates'], 1)
        self.assertEqual(AttendanceImport.objects.count(), 1)
        for stamp in ['2026-11-13T16:00:00', '2026-11-14T07:30:00']:
            self.assertEqual(self.send({'fichadas': [{'id': '123', 'fecha_hora': stamp}]}).json()['imported'], 1)
        batch = AttendanceImport.objects.get(imported_by_name='Fichador MB360')
        self.assertEqual(batch.imported_punches, 2)
        self.assertEqual(batch.total_lines, 2)
        self.assertEqual(AttendanceImport.objects.count(), 2)

    def test_other_endpoints_still_require_session(self):
        if 'cloud' in settings.INSTALLED_APPS:
            self.assertEqual(self.client.get('/api/auth/session', secure=True).status_code, 401)
        self.assertEqual(self.client.get('/asistencia/', secure=True).status_code, 302)

    def test_night_shift_retains_existing_rules(self):
        StaffMember.objects.create(dni='123', full_name='Noche', work_schedule='night_0710')
        payload = {'fichadas': [{'id': '123', 'fecha_hora': s} for s in ['2026-11-12T22:00:00','2026-11-13T07:10:00']]}
        self.assertEqual(self.send(payload).json()['imported'], 2)
        day = AttendanceDay.objects.get()
        self.assertEqual(day.work_date.isoformat(), '2026-11-12')
        self.assertIsNotNone(day.exit_at)

    def test_database_provisioning_and_business_restore_do_not_rotate_key(self):
        import hashlib
        FichadorSync.objects.create(pk=1, token_digest=hashlib.sha256(self.token.encode()).hexdigest())
        with patch.dict(os.environ, {'FICHADOR_TOKEN': ''}):
            self.assertEqual(self.send().status_code, 200)
            self.assertEqual(self.send(token='bad').status_code, 401)
        if 'cloud' not in settings.INSTALLED_APPS:
            return
        from cloud.backups import import_records
        from django.core import serializers
        from pathlib import Path
        import tempfile
        member = StaffMember.objects.create(dni='456', full_name='Prueba respaldo')
        state = FichadorSync.objects.get(pk=1)
        state.token_digest = '0' * 64
        handle = tempfile.NamedTemporaryFile(suffix='.json', delete=False)
        path = Path(handle.name)
        handle.close()
        path.write_text(serializers.serialize('json', [member, state]), encoding='utf-8')
        try:
            import_records(path)
        finally:
            path.unlink()
        self.assertEqual(FichadorSync.objects.get(pk=1).token_digest, hashlib.sha256(self.token.encode()).hexdigest())

    def test_out_of_range_dates_are_confirmed_but_never_imported(self):
        payload = {'fichadas': [{'id': '123', 'fecha_hora': '2001-01-01T07:30:00'},
                                {'id': '123', 'fecha_hora': '2099-01-01T07:30:00'},
                                {'id': '123', 'fecha_hora': '2026-11-13T07:30:00'}]}
        result = self.send(payload).json()
        # El agente confirma el lote: imported + duplicates == parsed y skipped == 0.
        self.assertEqual((result['parsed'], result['imported'], result['duplicates'], result['skipped']), (3, 1, 2, 0))
        self.assertEqual(result['out_of_range'], 2)
        self.assertEqual(AttendancePunch.objects.count(), 1)
        self.assertEqual(FichadorSync.objects.get().skipped_out_of_range, 2)
        check = self.send(payload, HTTP_X_FICHADOR_CHECK='1').json()
        self.assertEqual(check['missing'], [])

    def test_records_source_ip(self):
        self.send(REMOTE_ADDR='198.51.100.7')
        self.assertEqual(FichadorSync.objects.get().last_ip, '198.51.100.7')


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature


@skipUnlessDBFeature('has_select_for_update')
class FichadorConcurrencyTest(TransactionTestCase):
    def test_simultaneous_retry_has_single_import_and_coherent_days(self):
        from .fichador import receive, validate
        FichadorSync.objects.create(pk=1)
        StaffMember.objects.create(dni='123', full_name='Concurrencia')
        barrier = Barrier(2)
        def worker(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return receive(validate({'fichadas': [{'id': '123', 'fecha_hora': '2026-11-13T07:30:00'}]}))
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertEqual(sum(result['imported'] for result in results), 1)
        self.assertEqual(sum(result['duplicates'] for result in results), 1)
        self.assertEqual(AttendanceImport.objects.count(), 1)
        self.assertEqual(AttendanceDay.objects.count(), 1)

