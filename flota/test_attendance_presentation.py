from datetime import datetime, date, time, timedelta
from django.test import TestCase
from django.utils import timezone
from .test_limpieza import AdminClientMixin
from .models import StaffMember, AttendanceDay


class AttendancePresentationTests(AdminClientMixin, TestCase):
    def test_daily_cards_and_badges_use_existing_evaluation_without_saving(self):
        selected = date(2026, 11, 6)
        members = [StaffMember.objects.create(dni=str(881+i), full_name='Persona prueba '+str(i), work_schedule='morning') for i in range(3)]
        StaffMember.objects.create(dni='889', full_name='Inactiva', active=False)
        for member, hour in zip(members, (time(7, 30), time(9))):
            AttendanceDay.objects.create(staff_member=member, dni=member.dni, work_date=selected,
                entry_at=timezone.make_aware(datetime.combine(selected,hour)), status=AttendanceDay.MISSING_EXIT)
        before = list(AttendanceDay.objects.values())
        response = self.client.get('/asistencia/', {'fecha': selected.isoformat()})
        self.assertEqual(response.context['daily_summary'], {'total': 3, 'present': 2, 'late': 1, 'absent': 1})
        self.assertEqual([m.pk for m in response.context['missing_members']], [members[2].pk])
        self.assertContains(response, 'attendance-status-late')
        self.assertContains(response, 'sin fichada · pendientes de verificar')
        self.assertEqual(list(AttendanceDay.objects.values()), before)

    def test_general_view_keeps_latest_rows_but_cards_refer_only_to_today(self):
        member = StaffMember.objects.create(dni='891', full_name='Ficha anterior')
        yesterday = timezone.localdate()-timedelta(days=1)
        day = AttendanceDay.objects.create(staff_member=member, dni=member.dni, work_date=yesterday,
            entry_at=timezone.make_aware(datetime.combine(yesterday,time(7,30))), status=AttendanceDay.MISSING_EXIT)
        response = self.client.get('/asistencia/')
        self.assertTrue(response.context['general_view'])
        self.assertEqual(response.context['daily_summary']['present'], 0)
        self.assertEqual(response.context['daily_summary']['absent'], 1)
        self.assertEqual(response.context['attendance_groups'][0]['members'][0]['day'].pk, day.pk)
        self.assertContains(response, '?fecha='+yesterday.isoformat())
        self.assertContains(response, '>Hoy</a>')
        page = self.client.get('/asistencia/importar/')
        if page.status_code == 404:
            from django.urls import reverse
            page = self.client.get(reverse('attendance_upload'))
        self.assertContains(page, 'data-processing-label="Procesando archivo…"')
