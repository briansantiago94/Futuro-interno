from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .attendance_import import rebuild_attendance_days_for_dni, set_punch_type
from .fichador import receive, validate
from .forms import PhotoSizeMixin
from .models import AttendanceDay, AttendanceImport, AttendancePunch, StaffMember
from .pdf_exports import _safe_xml_text


class UploadAndExportTests(SimpleTestCase):
    def test_only_supported_image_signatures_and_stream_rewound(self):
        for header in (b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n', b'RIFF1234WEBP'):
            photo = SimpleUploadedFile('foto.png', header + b'payload')
            form = PhotoSizeMixin()
            form.cleaned_data = {'photo': photo}
            self.assertIs(form.clean_photo(), photo)
            self.assertEqual(photo.tell(), 0)
        for header in (b'imagen', b'<svg/>', b'GIF89a', b'RIFF1234WAVE'):
            form.cleaned_data['photo'] = SimpleUploadedFile('foto.png', header)
            with self.assertRaisesMessage(ValidationError, 'Formato de imagen inválido'):
                form.clean_photo()

    def test_unchanged_remote_photo_does_not_require_storage_read(self):
        photo = SimpleNamespace(_committed=True, size=12, read=Mock())
        form = PhotoSizeMixin()
        form.cleaned_data = {'photo': photo}
        self.assertIs(form.clean_photo(), photo)
        photo.read.assert_not_called()

    def test_formula_prefixes_neutralized_and_numeric_values_preserved(self):
        for text in ('=SUM(A1)', '+cmd', '@SUM(A1)', '-cmd', '\x00=1+1'):
            self.assertTrue(_safe_xml_text(text).startswith("'"))
        for text in ('-1', '-0', '-12.50', '-12,50', '-', '--', 'Nombre'):
            self.assertEqual(_safe_xml_text(text), text)

    def test_punch_type_still_saves_when_no_bulk_list_provided(self):
        punch = SimpleNamespace(punch_type='unknown', save=Mock())
        set_punch_type(punch, 'entry')
        punch.save.assert_called_once_with(update_fields=['punch_type'])


class AttendanceBatchTests(TestCase):
    def test_rebuild_batches_writes_and_preserves_classification(self):
        StaffMember.objects.create(dni='123', full_name='Persona')
        for day in range(1, 11):
            for hour in (7, 16):
                AttendancePunch.objects.create(dni='123',
                    punched_at=timezone.make_aware(datetime(2026, 10, day, hour)),
                    punch_type=AttendancePunch.UNKNOWN)
        with CaptureQueriesContext(connection) as queries:
            rebuild_attendance_days_for_dni('123')
        writes = [q['sql'].upper() for q in queries.captured_queries]
        self.assertEqual(sum(s.startswith('UPDATE "FLOTA_ATTENDANCEPUNCH"') for s in writes), 1)
        self.assertEqual(sum(s.startswith('INSERT INTO "FLOTA_ATTENDANCEDAY"') for s in writes), 1)
        self.assertEqual(AttendanceDay.objects.filter(status=AttendanceDay.COMPLETE).count(), 10)
        self.assertEqual(AttendancePunch.objects.filter(punch_type=AttendancePunch.ENTRY).count(), 10)
        self.assertEqual(AttendancePunch.objects.filter(punch_type=AttendancePunch.EXIT).count(), 10)
        rebuild_attendance_days_for_dni('123')
        self.assertEqual(AttendanceDay.objects.count(), 10)

    def test_daily_hash_chains_and_duplicate_retry_does_not_change_it(self):
        import hashlib
        first = validate({'fichadas': [{'id': '123', 'fecha_hora': '2026-11-13T07:30:00'}]})
        second = validate({'fichadas': [{'id': '123', 'fecha_hora': '2026-11-13T16:00:00'}]})
        receive(first)
        previous = AttendanceImport.objects.get().content_hash
        self.assertEqual(previous, hashlib.sha256(first[0]['raw_line'].encode()).hexdigest())
        receive(second)
        expected = hashlib.sha256(previous.encode() + b'\n' + second[0]['raw_line'].encode()).hexdigest()
        self.assertEqual(AttendanceImport.objects.get().content_hash, expected)
        receive(second)
        self.assertEqual(AttendanceImport.objects.get().content_hash, expected)
