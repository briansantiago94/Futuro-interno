from datetime import datetime, time, timedelta

from django.test import TestCase
from django.utils import timezone

from . import fichador
from .attendance_import import rebuild_attendance_days_for_dni
from .models import AppUser, AttendanceDay, AttendancePunch, DeletedPunch, StaffMember

ZONE = timezone.get_fixed_timezone(-180)


class ReviewPunchesTests(TestCase):
    """Fichadas a revisar: se corrigen, ignoran o borran desde la web y salen de la lista.
    Una fichada corregida hoy sigue siendo del día en que se fichó."""

    def setUp(self):
        user = AppUser.objects.get(name="Kevin")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        self.member = StaffMember.objects.create(dni="2", full_name="Santiago Prueba")
        # Antes de ayer: una entrada clara y, al otro día, una sola fichada a media mañana
        # sin nada antes ni después (no hay forma segura de saber qué es).
        self.day = timezone.localdate() - timedelta(days=2)
        self.first = self.punch(time(7, 15), "", days=-3)
        self.punch(time(16, 0), "", days=-3)
        self.doubt = self.punch(time(11, 45), "")
        rebuild_attendance_days_for_dni("2")
        self.doubt.refresh_from_db()
        self.assertTrue(self.doubt.needs_review)

    def punch(self, clock, state, days=0):
        when = timezone.make_aware(datetime.combine(self.day + timedelta(days=days), clock), ZONE)
        return AttendancePunch.objects.create(dni="2", staff_member=self.member, punched_at=when,
                                              punch_type="entry", device_state=state)

    def review_page(self, **params):
        response = self.client.get("/asistencia/revisar/", params)
        self.assertEqual(response.status_code, 200)
        return response

    def test_lista_completa_y_filtro_por_dia(self):
        page = self.review_page()
        self.assertContains(page, "Santiago Prueba")
        self.assertContains(page, f'?fecha={self.day:%Y-%m-%d}')
        self.assertContains(self.review_page(fecha=f"{self.day:%Y-%m-%d}"), "Santiago Prueba")
        other = self.day - timedelta(days=1)
        self.assertNotContains(self.review_page(fecha=f"{other:%Y-%m-%d}"), "Santiago Prueba")
        self.assertRedirects(self.client.get("/asistencia/revisar/", {"fecha": "no"}), "/asistencia/revisar/",
                             fetch_redirect_response=False)
        self.assertContains(self.client.get("/asistencia/"), "1 a revisar")

    def test_corregir_la_saca_de_la_lista_y_queda_en_su_dia(self):
        listing = f"/asistencia/revisar/?fecha={self.day:%Y-%m-%d}"
        response = self.client.post(f"/asistencia/fichadas/{self.doubt.pk}/corregir/",
                                    {"manual_type": "exit", "next": listing})
        self.assertRedirects(response, listing, fetch_redirect_response=False)
        self.doubt.refresh_from_db()
        self.assertEqual((self.doubt.punch_type, self.doubt.needs_review), ("exit", False))
        self.assertEqual(timezone.localdate(self.doubt.punched_at), self.day)
        self.assertNotContains(self.review_page(fecha=f"{self.day:%Y-%m-%d}"), "Santiago Prueba")
        # El día corregido es el de la fichada, no el de hoy.
        day = AttendanceDay.objects.get(dni="2", work_date=self.day)
        self.assertEqual(day.exit_at, self.doubt.punched_at)
        self.assertFalse(AttendanceDay.objects.filter(dni="2", work_date=timezone.localdate()).exists())

    def test_borrar_recalcula_su_dia_y_no_vuelve(self):
        response = self.client.post(f"/asistencia/fichadas/{self.doubt.pk}/borrar/", {"next": "/asistencia/revisar/"})
        self.assertRedirects(response, "/asistencia/revisar/", fetch_redirect_response=False)
        self.assertFalse(AttendancePunch.objects.filter(pk=self.doubt.pk).exists())
        self.assertTrue(DeletedPunch.objects.filter(dni="2", punched_at=self.doubt.punched_at).exists())
        self.assertFalse(AttendanceDay.objects.filter(dni="2", work_date=self.day).exists())
        self.assertTrue(AttendanceDay.objects.filter(dni="2", work_date=self.day - timedelta(days=3)).exists())
        self.assertContains(self.review_page(), "No hay fichadas para revisar")
        # La PC del reloj la vuelve a mandar (por ejemplo con "Enviar fichadas a la web"): no vuelve.
        stamp = timezone.localtime(self.doubt.punched_at, ZONE).strftime("%Y-%m-%dT%H:%M:%S")
        parsed = fichador.validate({"fichadas": [{"id": "2", "fecha_hora": stamp, "estado": 0}]})
        self.assertEqual(fichador.check_existing(parsed)["existing"], [0])
        result = fichador.receive(parsed)
        self.assertEqual((result["imported"], result["duplicates"]), (0, 1))
        self.assertFalse(AttendancePunch.objects.filter(dni="2", punched_at=self.doubt.punched_at).exists())

    def test_menu_en_la_ficha_y_permisos(self):
        page = self.client.get(f"/asistencia/personal/{self.member.pk}/")
        self.assertContains(page, "Borrar fichada")
        self.assertContains(page, "Es salida")
        self.assertEqual(self.client.get(f"/asistencia/fichadas/{self.doubt.pk}/borrar/").status_code, 405)
        self.client.logout()
        self.client.cookies.clear()
        self.client.post(f"/asistencia/fichadas/{self.doubt.pk}/borrar/")
        self.assertTrue(AttendancePunch.objects.filter(pk=self.doubt.pk).exists())
