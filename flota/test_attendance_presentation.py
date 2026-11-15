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

    def test_default_view_does_not_carry_yesterdays_rows_forward(self):
        member = StaffMember.objects.create(dni='891', full_name='Ficha anterior')
        yesterday = timezone.localdate()-timedelta(days=1)
        day = AttendanceDay.objects.create(staff_member=member, dni=member.dni, work_date=yesterday,
            entry_at=timezone.make_aware(datetime.combine(yesterday,time(7,30))), status=AttendanceDay.MISSING_EXIT)
        response = self.client.get('/asistencia/')
        self.assertEqual(response.context['selected_date'], timezone.localdate())
        self.assertEqual(response.context['daily_summary']['present'], 0)
        self.assertEqual(response.context['daily_summary']['absent'], 1)
        self.assertEqual(response.context['attendance_groups'], [])
        self.assertContains(response, 'Nadie fichó ese día')
        self.assertNotContains(response, 'Ver resumen general')
        self.assertNotContains(response, 'Última asistencia de cada persona')
        self.assertContains(response, '?fecha='+yesterday.isoformat())
        self.assertContains(response, '>Hoy</a>')
        page = self.client.get('/asistencia/importar/')
        if page.status_code == 404:
            from django.urls import reverse
            page = self.client.get(reverse('attendance_upload'))
        self.assertContains(page, 'data-processing-label="Procesando archivo…"')

    def test_default_and_explicit_dates_only_include_real_entry_or_exit(self):
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        members = [StaffMember.objects.create(dni=str(901+i), full_name='Filtro diario '+str(i)) for i in range(4)]
        for member, entry, exit in ((members[0], time(7, 30), None),
                                    (members[1], None, time(16)), (members[2], None, None)):
            AttendanceDay.objects.create(staff_member=member, dni=member.dni, work_date=today,
                entry_at=timezone.make_aware(datetime.combine(today, entry)) if entry else None,
                exit_at=timezone.make_aware(datetime.combine(today, exit)) if exit else None,
                status=AttendanceDay.REVIEW)
        previous = AttendanceDay.objects.create(staff_member=members[3], dni=members[3].dni,
            work_date=yesterday, entry_at=timezone.make_aware(datetime.combine(yesterday, time(7, 30))),
            status=AttendanceDay.MISSING_EXIT)
        AttendanceDay.objects.create(dni='999', work_date=today,
            entry_at=timezone.now(), status=AttendanceDay.UNKNOWN_PERSON)
        before = list(AttendanceDay.objects.values())
        for params in ({}, {'fecha': ''}, {'fecha': today.isoformat()}):
            with self.subTest(params=params):
                response = self.client.get('/asistencia/', params)
                rows = [item for group in response.context['attendance_groups'] for item in group['members']]
                self.assertEqual([row['member'].pk for row in rows], [members[0].pk, members[1].pk])
                self.assertEqual(response.context['displayed_people_count'], 2)
                self.assertContains(response, 'value="'+today.isoformat()+'"')
        response = self.client.get('/asistencia/', {'fecha': yesterday.isoformat()})
        self.assertEqual(response.context['attendance_groups'][0]['members'][0]['day'].pk, previous.pk)
        self.assertEqual(response.context['displayed_people_count'], 1)
        self.assertEqual(list(AttendanceDay.objects.values()), before)

    def test_invalid_date_redirects_instead_of_showing_history(self):
        self.assertRedirects(self.client.get('/asistencia/', {'fecha': 'fecha-invalida'}), '/asistencia/')
