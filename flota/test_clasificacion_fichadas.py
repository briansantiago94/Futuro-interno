from datetime import datetime

from django.test import TestCase
from django.utils import timezone

from .attendance_import import parse_attendance_lines, rebuild_attendance_days_for_dni
from .models import AttendanceDay, AttendancePunch, StaffMember


def at(text):
    return timezone.make_aware(datetime.strptime(text, "%d/%m/%Y %H:%M"))


class PunchClassificationTests(TestCase):
    def punches(self, dni, *rows):
        created = []
        for row in rows:
            parts = row.split(" ")
            state = parts[2] if len(parts) > 2 else ""
            created.append(AttendancePunch.objects.create(
                dni=dni, punched_at=at(parts[0] + " " + parts[1]),
                punch_type=AttendancePunch.UNKNOWN, device_state=state))
        rebuild_attendance_days_for_dni(dni)
        return [AttendancePunch.objects.get(pk=punch.pk) for punch in created]

    def types(self, punches):
        return [punch.punch_type for punch in punches]

    def test_long_day_does_not_invert_following_days(self):
        # Caso real: un día de 15 h ya no da vuelta el resto de la semana.
        StaffMember.objects.create(dni="2", full_name="Santiago Ruiz")
        punches = self.punches(
            "2",
            "14/12/2026 06:38", "14/12/2026 21:53",
            "15/12/2026 07:20", "15/12/2026 21:51",
            "16/12/2026 07:16", "16/12/2026 21:51",
            "17/12/2026 07:19",
        )
        E, S = AttendancePunch.ENTRY, AttendancePunch.EXIT
        self.assertEqual(self.types(punches), [E, S, E, S, E, S, E])
        day = AttendanceDay.objects.get(dni="2", work_date="2026-12-15")
        self.assertEqual(timezone.localtime(day.entry_at).hour, 7)
        self.assertEqual(timezone.localtime(day.exit_at).hour, 21)

    def test_wrong_button_is_corrected_and_noted(self):
        StaffMember.objects.create(dni="7", full_name="Ana")
        punches = self.punches(
            "7",
            "07/12/2026 07:15 entry", "07/12/2026 16:05 exit",
            "08/12/2026 07:12 entry", "08/12/2026 16:02 entry",  # apretó Entrada al salir
            "09/12/2026 07:20 entry", "09/12/2026 16:10 exit",
        )
        self.assertEqual(punches[3].punch_type, AttendancePunch.EXIT)
        self.assertIn("Se apretó Entrada", punches[3].classification_note)
        self.assertEqual(punches[4].punch_type, AttendancePunch.ENTRY)
        day = AttendanceDay.objects.get(dni="7", work_date="2026-12-08")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertIn("botón mal apretado", day.notes)

    def test_button_settles_an_otherwise_ambiguous_shift(self):
        # Sin botón, 22:00 y 06:00 para alguien de mañana se leerían como un turno noche.
        StaffMember.objects.create(dni="8", full_name="Beto")
        punches = self.punches("8", "07/12/2026 22:00 exit", "08/12/2026 06:00 entry", "08/12/2026 15:58 exit")
        self.assertEqual(self.types(punches), [AttendancePunch.EXIT, AttendancePunch.ENTRY, AttendancePunch.EXIT])

    def test_forgotten_exit_stays_in_its_day(self):
        StaffMember.objects.create(dni="9", full_name="Ceci")
        punches = self.punches(
            "9",
            "07/12/2026 07:15",  # se olvidó de fichar la salida
            "08/12/2026 07:18", "08/12/2026 16:01",
            "09/12/2026 07:10", "09/12/2026 16:03",
        )
        E, S = AttendancePunch.ENTRY, AttendancePunch.EXIT
        self.assertEqual(self.types(punches), [E, E, S, E, S])
        first = AttendanceDay.objects.get(dni="9", work_date="2026-12-07")
        self.assertIn("estimada", first.notes)

    def test_double_press_is_ignored(self):
        StaffMember.objects.create(dni="10", full_name="Dani")
        punches = self.punches("10", "07/12/2026 07:15", "07/12/2026 07:16", "07/12/2026 16:00")
        self.assertEqual(self.types(punches), [AttendancePunch.ENTRY, AttendancePunch.UNKNOWN, AttendancePunch.EXIT])
        self.assertIn("repetida", punches[1].classification_note)

    def test_manual_correction_wins_and_survives_rebuild(self):
        StaffMember.objects.create(dni="11", full_name="Eli")
        punches = self.punches("11", "07/12/2026 07:15", "07/12/2026 16:00")
        punches[1].manual_type = AttendancePunch.ENTRY
        punches[1].manual_by_name = "Santiago"
        punches[1].save()
        rebuild_attendance_days_for_dni("11")
        rebuild_attendance_days_for_dni("11")
        punch = AttendancePunch.objects.get(pk=punches[1].pk)
        self.assertEqual(punch.punch_type, AttendancePunch.ENTRY)
        self.assertIn("Corregida a mano", punch.classification_note)

    def test_manual_ignore_drops_the_punch(self):
        StaffMember.objects.create(dni="12", full_name="Fede")
        punches = self.punches("12", "07/12/2026 07:15", "07/12/2026 11:00", "07/12/2026 16:00")
        punches[1].manual_type = AttendancePunch.MANUAL_IGNORE
        punches[1].save()
        rebuild_attendance_days_for_dni("12")
        self.assertEqual(
            list(AttendancePunch.objects.filter(dni="12").order_by("punched_at").values_list("punch_type", flat=True)),
            [AttendancePunch.ENTRY, AttendancePunch.UNKNOWN, AttendancePunch.EXIT],
        )

    def test_manual_marks_are_respected_even_minutes_apart(self):
        StaffMember.objects.create(dni="15", full_name="Ines")
        AttendancePunch.objects.create(dni="15", punched_at=at("07/12/2026 07:15"), punch_type="unknown", manual_type="entry")
        AttendancePunch.objects.create(dni="15", punched_at=at("07/12/2026 07:20"), punch_type="unknown", manual_type="exit")
        rebuild_attendance_days_for_dni("15")
        self.assertEqual(
            list(AttendancePunch.objects.filter(dni="15").order_by("punched_at").values_list("punch_type", flat=True)),
            [AttendancePunch.ENTRY, AttendancePunch.EXIT],
        )

    def test_clock_without_buttons_is_not_trusted(self):
        # Si el reloj marca siempre lo mismo, el botón no aporta y no penaliza.
        StaffMember.objects.create(dni="13", full_name="Gabi")
        punches = self.punches(
            "13",
            "07/12/2026 07:15 entry", "07/12/2026 16:00 entry",
            "08/12/2026 07:15 entry", "08/12/2026 16:00 entry",
        )
        self.assertEqual(self.types(punches), [AttendancePunch.ENTRY, AttendancePunch.EXIT] * 2)
        self.assertEqual(punches[1].classification_note, "")

    def test_doubtful_punch_is_flagged_for_review(self):
        StaffMember.objects.create(dni="14", full_name="Hugo")
        # Una sola fichada a media mañana, sin nada antes ni después: no hay forma segura de saberlo.
        punches = self.punches("14", "07/12/2026 11:45")
        flagged = [punch for punch in punches if punch.needs_review]
        self.assertTrue(flagged)
        self.assertIn("Dudosa", flagged[0].classification_note)
        day = AttendanceDay.objects.filter(dni="14").first()
        self.assertEqual(day.status, AttendanceDay.REVIEW)

    def test_dat_reads_button_column(self):
        parsed, skipped = parse_attendance_lines(
            b"             2\t2026-12-14 06:38:33\t1\t0\t1\t0\r\n"
            b"             2\t2026-12-14 21:53:02\t1\t1\t1\t0\r\n"
            b"2 14/12/2026 22:10\n"
        )
        self.assertEqual(skipped, [])
        self.assertEqual([item["device_state"] for item in parsed], ["entry", "exit", ""])


class PunchCorrectionViewTests(TestCase):
    def setUp(self):
        from .models import AppUser
        user = AppUser.objects.get(name="Kevin")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        self.member = StaffMember.objects.create(dni="21", full_name="Iris")
        self.entry = AttendancePunch.objects.create(dni="21", staff_member=self.member, punched_at=at("07/12/2026 07:15"), punch_type="unknown")
        self.exit = AttendancePunch.objects.create(dni="21", staff_member=self.member, punched_at=at("07/12/2026 16:00"), punch_type="unknown")
        rebuild_attendance_days_for_dni("21")

    def test_admin_marks_and_reverts_a_punch(self):
        url = f"/asistencia/fichadas/{self.exit.pk}/corregir/"
        response = self.client.post(url, {"manual_type": "entry", "next": f"/asistencia/personal/{self.member.pk}/"})
        self.assertRedirects(response, f"/asistencia/personal/{self.member.pk}/", fetch_redirect_response=False)
        punch = AttendancePunch.objects.get(pk=self.exit.pk)
        self.assertEqual((punch.punch_type, punch.manual_type, punch.manual_by_name), ("entry", "entry", "Kevin"))
        page = self.client.get(f"/asistencia/personal/{self.member.pk}/")
        self.assertContains(page, "Corregida a mano")
        self.assertContains(page, 'name="manual_type"')

        self.client.post(url, {"manual_type": ""})
        punch.refresh_from_db()
        self.assertEqual((punch.punch_type, punch.manual_type, punch.manual_at), ("exit", "", None))

    def test_rejects_invalid_choice_get_and_external_next(self):
        url = f"/asistencia/fichadas/{self.exit.pk}/corregir/"
        self.assertEqual(self.client.post(url, {"manual_type": "salida"}).status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url, {"manual_type": "exit", "next": "https://evil.example/"})
        self.assertRedirects(response, f"/asistencia/personal/{self.member.pk}/", fetch_redirect_response=False)

    def test_requires_login(self):
        self.client.logout()
        self.client.cookies.clear()
        response = self.client.post(f"/asistencia/fichadas/{self.exit.pk}/corregir/", {"manual_type": "entry"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendancePunch.objects.get(pk=self.exit.pk).manual_type, "")


class ReclassifyCommandTests(TestCase):
    def test_reclassifies_history_and_reports(self):
        from io import StringIO
        from django.core.management import call_command
        StaffMember.objects.create(dni="2", full_name="Santiago Ruiz")
        wrong = [("14/12/2026 06:38", "entry"), ("14/12/2026 21:53", "entry"), ("15/12/2026 07:20", "exit")]
        for when, kind in wrong:
            AttendancePunch.objects.create(dni="2", punched_at=at(when), punch_type=kind)
        out = StringIO()
        call_command("reclasificar_fichadas", stdout=out)
        self.assertIn("2 cambiaron de tipo", out.getvalue())
        self.assertEqual(
            list(AttendancePunch.objects.order_by("punched_at").values_list("punch_type", flat=True)),
            ["entry", "exit", "entry"],
        )
