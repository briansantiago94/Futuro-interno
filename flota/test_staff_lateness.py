from datetime import date, datetime, time, timedelta
from unittest.mock import patch
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from .test_limpieza import AdminClientMixin
from .models import StaffMember, AttendanceDay
from .attendance_schedule import DEFAULT_SCHEDULES


class StaffLatenessTests(AdminClientMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.member = StaffMember.objects.create(dni='99128', full_name='Historial tardanzas', work_schedule='morning')
        self.url = reverse('staff_detail', args=[self.member.pk])
        self.patch = patch('flota.attendance_schedule.schedules', return_value=DEFAULT_SCHEDULES)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        for day, entry in [(1,time(7,40)),(2,time(8,40)),(3,time(8,45))]:
            self.add_day(date(2026,1,day), entry)

    def add_day(self, work_date, entry):
        return AttendanceDay.objects.create(staff_member=self.member,dni=self.member.dni,work_date=work_date,
            entry_at=timezone.make_aware(datetime.combine(work_date,entry)),status=AttendanceDay.MISSING_EXIT)

    def test_default_total_excludes_tolerance_and_is_not_limited_to_current_page(self):
        for offset in range(70):
            self.add_day(date(2026,2,1)+timedelta(days=offset),time(7,30))
        before = list(AttendanceDay.objects.values())
        for params in ({},{'pagina':2}):
            page = self.client.get(self.url,params)
            self.assertEqual(page.context['late_minutes'],145)
            self.assertTrue(page.context['full_history'])
            self.assertEqual(page.context['date_from'],'')
            self.assertContains(page,'145 min (2 h 25 min)')
        self.assertEqual(list(AttendanceDay.objects.values()),before)

    def test_range_filters_both_total_and_list_including_boundaries(self):
        page = self.client.get(self.url,{'date_from':'2026-01-02','date_to':'2026-01-02','origen':'asistencia','fecha':'2026-01-03'})
        self.assertEqual(page.context['late_minutes'],70)
        self.assertEqual(page.context['page_obj'].paginator.count,1)
        self.assertEqual(page.context['days'][0].work_date,date(2026,1,2))
        self.assertContains(page,'origen=asistencia')
        page = self.client.get(self.url,{'date_to':'2026-01-01'})
        self.assertEqual(page.context['late_minutes'],0)
        self.assertEqual(page.context['page_obj'].paginator.count,1)

    def test_invalid_or_inverted_dates_are_explained_without_unfiltered_totals(self):
        for params in ({'date_from':'2026-02-30'},{'date_from':'2026-02-01','date_to':'2026-01-01'}):
            page = self.client.get(self.url,params)
            self.assertTrue(page.context['range_error'])
            self.assertEqual(page.context['late_minutes'],0)
            self.assertEqual(page.context['page_obj'].paginator.count,0)

    def test_night_schedule_uses_its_own_start_and_person_date_index(self):
        self.member.work_schedule='night_0710'
        self.member.save()
        page = self.client.get(self.url)
        self.assertEqual(page.context['late_minutes'],0)
        self.add_day(date(2026,1,4),time(22,20))
        page = self.client.get(self.url,{'date_from':'2026-01-04'})
        self.assertEqual(page.context['late_minutes'],20)
        plan = AttendanceDay.objects.filter(staff_member=self.member,work_date__gte=date(2026,1,1)).explain()
        self.assertIn('flota_att_staff_date_idx',plan)
