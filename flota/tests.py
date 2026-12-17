import os
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, modify_settings, override_settings
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .attendance_import import parse_attendance_lines
from .forms import AccessEntryForm, ConcreteDeliveryForm, DepartureForm, EntryCloseForm, MovementTollForm
from .excel_import import (
    adjust_return_datetime,
    build_alias_index,
    import_manual_candidates,
    import_safe_candidates,
    match_vehicle,
    parse_all_archives,
    parse_archive,
)
from .models import (
    AccessEntry,
    AppUser,
    AttendanceDay,
    AttendanceImport,
    AttendancePunch,
    ConcreteDelivery,
    FrequentDriver,
    LoginAttempt,
    Movement,
    Notification,
    SpreadsheetArchive,
    StaffGroup,
    StaffMember,
    Vehicle,
    WorkSite,
)
from .middleware import DatabaseSafetyMiddleware
from .reports import access_report, destination_report, month_period, period_from_request, period_report
from .services.local_protocol import normalize_desktop_header
from .services.operational_reset import clear_operational_history
from .services.database_safety import DatabaseSafetyError, create_drive_backup_if_changed, integrity_check


class ConcreteDeliveryTests(TestCase):
    def test_new_concrete_entry_records_automatic_entry_time(self):
        form = ConcreteDeliveryForm(data={"remittance_number": "r-100", "cubic_meters": "7.5", "destination": "Obra Alberdi"})
        self.assertTrue(form.is_valid(), form.errors)
        delivery = form.save()
        self.assertEqual(delivery.remittance_number, "R-100")
        self.assertIsNotNone(delivery.entered_at)
        self.assertIsNone(delivery.exited_at)

    def test_close_button_assigns_current_exit_time_once(self):
        user = AppUser.objects.create(name="Administrador", role=AppUser.ROLE_ADMIN)
        user.set_password("1573")
        user.save(update_fields=["password_hash"])
        delivery = ConcreteDelivery.objects.create(remittance_number="R-102", cubic_meters="6", destination="Obra Norte")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        response = self.client.post(f"/hormigon/{delivery.pk}/cerrar/")
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertIsNotNone(delivery.exited_at)

    def test_concrete_entry_can_be_edited_and_deleted_from_the_action_menu(self):
        user = AppUser.objects.create(name="Administrador", role=AppUser.ROLE_ADMIN)
        user.set_password("1573")
        user.save(update_fields=["password_hash"])
        delivery = ConcreteDelivery.objects.create(remittance_number="R-103", cubic_meters="6", destination="Obra Norte")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.post(
            f"/hormigon/{delivery.pk}/editar/",
            {
                "supplier_name": "  Hormigones del Sur  ",
                "remittance_number": "R-104",
                "cubic_meters": "8.5",
                "destination": "Obra Alberdi",
                "entered_at": "2026-08-26T07:30",
                "exited_at": "2026-08-26T08:45",
                "next": "/hormigon/historial/",
            },
        )
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.supplier_name, "Hormigones del Sur")
        self.assertEqual(delivery.remittance_number, "R-104")
        self.assertEqual(delivery.destination, "Obra Alberdi")
        self.assertIsNotNone(delivery.exited_at)

        response = self.client.post(f"/hormigon/{delivery.pk}/eliminar/", {"next": "/hormigon/"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ConcreteDelivery.objects.filter(pk=delivery.pk).exists())

    def test_concrete_dashboard_can_show_every_month_in_the_selected_year(self):
        user = AppUser.objects.create(name="Administrador meses", role=AppUser.ROLE_ADMIN)
        user.set_password("1573")
        user.save(update_fields=["password_hash"])
        january = timezone.make_aware(datetime(2025, 1, 10, 8, 0))
        august = timezone.make_aware(datetime(2025, 8, 10, 8, 0))
        ConcreteDelivery.objects.create(remittance_number="R-ENE", cubic_meters="5", destination="Obra Enero", entered_at=january)
        ConcreteDelivery.objects.create(remittance_number="R-AGO", cubic_meters="7", destination="Obra Agosto", entered_at=august)
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/hormigon/", {"month": "", "year": "2025"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary"]["entries"], 2)
        self.assertEqual(response.context["summary"]["cubic_meters"], 12)
        self.assertContains(response, "Todos los meses de 2025")


class OperationalHistoryResetTests(TestCase):
    def test_reset_removes_all_history_and_preserves_catalogs(self):
        group = StaffGroup.objects.create(name="Obras")
        staff = StaffMember.objects.create(full_name="Personal de prueba", dni="26841004", group=group)
        vehicle = Vehicle.objects.create(name="Camioneta", identifier="TST001")
        driver = FrequentDriver.objects.create(name="Chofer de prueba")
        worksite = WorkSite.objects.create(name="Obra de prueba")
        uploaded_file = SimpleUploadedFile("fichadas.txt", b"26841004 07:30")
        attendance_import = AttendanceImport.objects.create(
            original_name="fichadas.txt",
            file=uploaded_file,
        )
        AttendancePunch.objects.create(
            staff_member=staff,
            dni=staff.dni,
            punched_at=timezone.now(),
            punch_type=AttendancePunch.ENTRY,
            source_import=attendance_import,
        )
        AttendanceDay.objects.create(
            staff_member=staff,
            dni=staff.dni,
            name_snapshot=staff.full_name,
            work_date=timezone.localdate(),
            status=AttendanceDay.MISSING_EXIT,
            latest_import=attendance_import,
        )
        Movement.objects.create(vehicle=vehicle, driver_name=driver.name, destination=worksite.name)
        AccessEntry.objects.create(driver_name="Visita", vehicle_text="ABC123")
        ConcreteDelivery.objects.create(
            remittance_number="R-100",
            cubic_meters="6",
            destination="Obra de prueba",
        )

        clear_operational_history()

        self.assertFalse(AttendanceImport.objects.exists())
        self.assertFalse(AttendancePunch.objects.exists())
        self.assertFalse(AttendanceDay.objects.exists())
        self.assertFalse(Movement.objects.exists())
        self.assertFalse(AccessEntry.objects.exists())
        self.assertFalse(ConcreteDelivery.objects.exists())
        self.assertTrue(StaffMember.objects.filter(pk=staff.pk, dni="26841004").exists())
        self.assertTrue(StaffGroup.objects.filter(pk=group.pk).exists())
        self.assertTrue(Vehicle.objects.filter(pk=vehicle.pk).exists())
        self.assertTrue(FrequentDriver.objects.filter(pk=driver.pk).exists())
        self.assertTrue(WorkSite.objects.filter(pk=worksite.pk).exists())






class DatabaseSafetyMiddlewareTests(TestCase):
    def setUp(self):
        self.middleware = DatabaseSafetyMiddleware(lambda request: None)
        self.factory = RequestFactory()

    @patch("flota.middleware.create_automatic_backup")
    def test_backup_management_posts_do_not_overwrite_restore_source(self, create_backup_mock):
        with patch.object(
            __import__("flota.middleware", fromlist=["settings"]).settings,
            "DATABASES",
            {"default": {"NAME": "C:/datos/futuro_construcciones.db"}},
        ):
            for path in DatabaseSafetyMiddleware.MANAGED_BACKUP_PATHS:
                request = self.factory.post(path)
                self.assertIsNone(self.middleware.process_view(request, lambda: None, (), {}))

        create_backup_mock.assert_not_called()

    @patch("flota.middleware.create_automatic_backup")
    def test_regular_post_updates_only_the_automatic_backup(self, create_backup_mock):
        with patch.object(
            __import__("flota.middleware", fromlist=["settings"]).settings,
            "DATABASES",
            {"default": {"NAME": "C:/datos/futuro_construcciones.db"}},
        ):
            request = self.factory.post("/vehiculos/nuevo/")
            request.app_user = AppUser(name="Auditor sintético", role=AppUser.ROLE_ADMIN)
            self.assertIsNone(self.middleware.process_view(request, lambda: None, (), {}))

        create_backup_mock.assert_called_once_with()


class DriveBackupTests(TestCase):
    def setUp(self):
        self.temporary_dir = Path(tempfile.mkdtemp())
        self.source = self.temporary_dir / "principal.db"
        self.target = self.temporary_dir / "backups" / "respaldo_drive.db"
        self.state = self.temporary_dir / "config" / "drive_backup_state.json"
        connection = sqlite3.connect(self.source)
        try:
            connection.execute("CREATE TABLE datos (valor TEXT)")
            connection.execute("INSERT INTO datos VALUES ('inicial')")
            connection.commit()
        finally:
            connection.close()
        self.patchers = [
            patch("flota.services.database_safety.database_path", return_value=self.source),
            patch("flota.services.database_safety.drive_backup_path", return_value=self.target),
            patch("flota.services.database_safety.drive_backup_state_path", return_value=self.state),
            patch("flota.services.database_safety.config_dir", return_value=self.state.parent),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patchers):
            patcher.stop()
        shutil.rmtree(self.temporary_dir, ignore_errors=True)

    def test_drive_backup_is_created_only_after_database_changes(self):
        first = create_drive_backup_if_changed()
        first_modified = self.target.stat().st_mtime_ns
        second = create_drive_backup_if_changed()

        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(self.target.stat().st_mtime_ns, first_modified)
        self.assertTrue(integrity_check(self.target)[0])

        connection = sqlite3.connect(self.source)
        try:
            connection.execute("INSERT INTO datos VALUES ('nuevo')")
            connection.commit()
        finally:
            connection.close()

        third = create_drive_backup_if_changed()
        backup_connection = sqlite3.connect(self.target)
        try:
            total = backup_connection.execute("SELECT COUNT(*) FROM datos").fetchone()[0]
        finally:
            backup_connection.close()

        self.assertTrue(third["created"])
        self.assertEqual(total, 2)

    def test_failed_drive_replace_preserves_previous_valid_backup(self):
        create_drive_backup_if_changed()
        previous_content = self.target.read_bytes()
        connection = sqlite3.connect(self.source)
        try:
            connection.execute("INSERT INTO datos VALUES ('cambio bloqueado')")
            connection.commit()
        finally:
            connection.close()

        original_replace = os.replace

        def fail_only_for_drive_target(source, destination):
            if Path(destination) == self.target:
                raise PermissionError("Drive está usando el archivo")
            return original_replace(source, destination)

        with patch("flota.services.database_safety.os.replace", side_effect=fail_only_for_drive_target):
            with self.assertRaises(DatabaseSafetyError):
                create_drive_backup_if_changed()

        self.assertEqual(self.target.read_bytes(), previous_content)
        self.assertTrue(integrity_check(self.target)[0])


class DesktopLocalProtocolTests(TestCase):
    def test_electron_origin_is_normalized_without_disabling_csrf(self):
        self.assertEqual(normalize_desktop_header("origin", "futuro://app"), "http://app.local")
        self.assertEqual(
            normalize_desktop_header("referer", "futuro://app/ingresar/"),
            "http://app.local/ingresar/",
        )

    def test_unrelated_origins_are_not_trusted(self):
        self.assertEqual(
            normalize_desktop_header("origin", "https://otro-sitio.example"),
            "https://otro-sitio.example",
        )



class SeededCatalogTestCase(TestCase):
    """Datos explícitos de prueba: la nueva entrega inicia sin catálogos."""
    @classmethod
    def setUpTestData(cls):
        import importlib
        from django.apps import apps
        super().setUpTestData()
        importlib.import_module("flota.migrations.0002_seed_initial_vehicles").seed_initial_vehicles(apps, None)
        importlib.import_module("flota.migrations.0005_frequentdriver").seed_frequent_drivers(apps, None)
        importlib.import_module("flota.migrations.0006_vehiclealias_movement_source_archive_and_more").seed_vehicle_aliases(apps, None)
        Vehicle.objects.filter(identifier__in=["AYH294", "EYA102"]).update(uses_estimated_distance=True)


class MileageRulesTests(SeededCatalogTestCase):
    def test_departure_blocks_km_lower_than_last_registered(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST001",
            tracks_mileage=True,
            current_km=1000,
        )

        form = DepartureForm(
            data={
                "vehicle": vehicle.pk,
                "driver_custom": "Juan Perez",
                "departure_km": 999,
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("menor", str(form.errors["departure_km"]))

    def test_departure_requires_confirmation_for_large_km_jump(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST002",
            tracks_mileage=True,
            current_km=1000,
        )

        warning_form = DepartureForm(
            data={
                "vehicle": vehicle.pk,
                "driver_custom": "Juan Perez",
                "departure_km": 3501,
            }
        )
        self.assertFalse(warning_form.is_valid())
        self.assertIsNotNone(warning_form.mileage_warning)

        confirmed_form = DepartureForm(
            data={
                "vehicle": vehicle.pk,
                "driver_custom": "Juan Perez",
                "departure_km": 3501,
                "confirm_mileage": "1",
            }
        )
        self.assertTrue(confirmed_form.is_valid())
        movement = confirmed_form.save()

        vehicle.refresh_from_db()
        movement.refresh_from_db()
        self.assertIsNone(movement.distance_km)
        self.assertEqual(vehicle.current_km, 3501)
        self.assertEqual(movement.driver_name, "Juan Perez")

    def test_departure_accepts_frequent_driver(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST004",
            tracks_mileage=False,
        )
        driver = FrequentDriver.objects.get(name="Fernando. P")

        form = DepartureForm(
            data={
                "vehicle": vehicle.pk,
                "driver_choice": driver.pk,
            }
        )

        self.assertTrue(form.is_valid())
        movement = form.save()
        self.assertEqual(movement.driver_name, "Fernando. P")

    def test_departure_saves_worksite_destination(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST005",
            tracks_mileage=False,
        )
        driver = FrequentDriver.objects.get(name="Fernando. P")
        worksite = WorkSite.objects.create(name="Obra Centro")

        form = DepartureForm(
            data={
                "vehicle": vehicle.pk,
                "driver_choice": driver.pk,
                "worksite_choice": worksite.pk,
            }
        )

        self.assertTrue(form.is_valid())
        movement = form.save()
        self.assertEqual(movement.destination, "Obra Centro")

    def test_departure_allows_estimated_distance_vehicle_without_departure_km(self):
        vehicle = Vehicle.objects.get(identifier="AYH294")
        driver = FrequentDriver.objects.get(name="Rudi")

        form = DepartureForm(
            data={
                "vehicle": vehicle.pk,
                "driver_choice": driver.pk,
            }
        )

        self.assertTrue(form.is_valid())
        movement = form.save()
        self.assertIsNone(movement.departure_km)

    def test_entry_close_calculates_distance_and_saves_multiple_remittances(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST003",
            tracks_mileage=True,
            current_km=5000,
        )
        movement = Movement.objects.create(
            departure_at=timezone.now() - timedelta(hours=1),
            vehicle=vehicle,
            driver_name="Maria Lopez",
            departure_km=5000,
        )

        form = EntryCloseForm(
            movement,
            data={
                "return_km": 5125,
                "remittances": "R-100\nR-101",
                "notes": "Sin novedades",
            },
        )

        self.assertTrue(form.is_valid())
        form.save()

        movement.refresh_from_db()
        vehicle.refresh_from_db()
        self.assertEqual(movement.distance_km, 125)
        self.assertEqual(vehicle.current_km, 5125)
        self.assertEqual(list(movement.remittances.values_list("number", flat=True)), ["R-100", "R-101"])

    def test_entry_close_suggests_editable_departure_km_prefix(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST006",
            tracks_mileage=True,
            current_km=205709,
        )
        movement = Movement.objects.create(
            vehicle=vehicle,
            driver_name="Maria Lopez",
            departure_km=205709,
        )

        form = EntryCloseForm(movement)

        self.assertEqual(form.initial["return_km"], 205)
        self.assertTrue(form.fields["return_km"].widget.attrs["autofocus"])
        self.assertNotIn("readonly", form.fields["return_km"].widget.attrs)
        self.assertNotIn("disabled", form.fields["return_km"].widget.attrs)

    def test_entry_close_keeps_the_complete_km_submitted_by_the_user(self):
        vehicle = Vehicle.objects.create(
            name="TEST",
            identifier="TST007",
            tracks_mileage=True,
            current_km=205709,
        )
        movement = Movement.objects.create(
            departure_at=timezone.now() - timedelta(hours=1),
            vehicle=vehicle,
            driver_name="Maria Lopez",
            departure_km=205709,
        )

        form = EntryCloseForm(movement, data={"return_km": "206745", "remittances": "", "notes": ""})

        self.assertEqual(form["return_km"].value(), "206745")
        self.assertTrue(form.is_valid())

    def test_entry_close_estimated_distance_uses_return_km_as_distance(self):
        vehicle = Vehicle.objects.get(identifier="AYH294")
        movement = Movement.objects.create(
            departure_at=timezone.now() - timedelta(hours=1),
            vehicle=vehicle,
            driver_name="Rudi",
        )

        form = EntryCloseForm(
            movement,
            data={
                "return_km": 4,
                "remittances": "",
                "notes": "",
            },
        )

        self.assertTrue(form.is_valid())
        form.save()

        movement.refresh_from_db()
        vehicle.refresh_from_db()
        self.assertIsNone(movement.departure_km)
        self.assertEqual(movement.return_km, 4)
        self.assertEqual(movement.distance_km, 4)
        self.assertTrue(movement.distance_is_estimated)
        self.assertIsNone(vehicle.current_km)


class ReportTests(SeededCatalogTestCase):
    def test_monthly_period_accepts_all_months(self):
        request = RequestFactory().get(
            "/reportes/",
            {"period": "monthly", "month": "", "year": "2025"},
        )

        kind, selected_date, start, end, label = period_from_request(request)

        self.assertEqual(kind, "monthly")
        self.assertEqual(selected_date, date(2025, 1, 1))
        self.assertEqual(timezone.localtime(start).date(), date(2025, 1, 1))
        self.assertEqual(timezone.localtime(end).date(), date(2026, 1, 1))
        self.assertEqual(label, "Todos los meses de 2025")

    def test_monthly_period_ignores_a_hidden_daily_date(self):
        request = RequestFactory().get(
            "/reportes/",
            {"period": "monthly", "date": "2026-01-03", "month": "8", "year": "2026"},
        )

        kind, selected_date, start, _end, label = period_from_request(request)

        self.assertEqual(kind, "monthly")
        self.assertEqual(selected_date, date(2026, 8, 1))
        self.assertEqual(timezone.localtime(start).date(), date(2026, 8, 1))
        self.assertEqual(label, "Agosto 2026")

    def test_weekly_period_uses_selected_month_week_and_year(self):
        request = RequestFactory().get(
            "/reportes/",
            {"period": "weekly", "date": "2026-01-03", "month": "8", "week": "2", "year": "2026"},
        )

        kind, selected_date, start, end, label = period_from_request(request)

        self.assertEqual(kind, "weekly")
        self.assertEqual(selected_date, date(2026, 8, 1))
        self.assertEqual(timezone.localtime(start).date(), date(2026, 8, 8))
        self.assertEqual(timezone.localtime(end).date(), date(2026, 8, 15))
        self.assertEqual(label, "Semana 2 de Agosto 2026")

    def test_period_report_only_includes_vehicles_with_usage(self):
        used_vehicle = Vehicle.objects.create(
            name="USADO",
            identifier="USD001",
            tracks_mileage=True,
            current_km=120,
        )
        unused_vehicle = Vehicle.objects.create(
            name="SIN USO",
            identifier="SUS001",
            tracks_mileage=True,
            current_km=50,
        )
        now = timezone.now()
        Movement.objects.create(
            vehicle=used_vehicle,
            driver_name="Carlos",
            departure_at=now,
            return_at=now,
            departure_km=100,
            return_km=120,
        )

        start, end = month_period(timezone.localdate().year, timezone.localdate().month)
        rows = period_report(start, end)
        vehicle_ids = {row["vehicle"].id for row in rows}

        self.assertIn(used_vehicle.id, vehicle_ids)
        self.assertNotIn(unused_vehicle.id, vehicle_ids)

    def test_period_report_sums_estimated_distance(self):
        vehicle = Vehicle.objects.get(identifier="AYH294")
        now = timezone.now()
        Movement.objects.create(
            vehicle=vehicle,
            driver_name="Rudi",
            departure_at=now,
            return_at=now,
            return_km=9,
        )

        start, end = month_period(timezone.localdate().year, timezone.localdate().month)
        rows = period_report(start, end)
        row = next(row for row in rows if row["vehicle"].id == vehicle.id)

        self.assertEqual(row["km_total"], 9)

    def test_period_report_excludes_deleted_movements(self):
        vehicle = Vehicle.objects.create(
            name="BORRADO",
            identifier="BOR001",
            tracks_mileage=True,
        )
        now = timezone.now()
        Movement.objects.create(
            vehicle=vehicle,
            driver_name="Carlos",
            departure_at=now,
            return_at=now,
            departure_km=100,
            return_km=150,
            is_deleted=True,
        )

        start, end = month_period(timezone.localdate().year, timezone.localdate().month)
        rows = period_report(start, end)

        self.assertFalse(any(row["vehicle"].id == vehicle.id for row in rows))

    def test_report_groups_movements_by_destination(self):
        vehicle = Vehicle.objects.create(
            name="DESTINO",
            identifier="DES001",
            tracks_mileage=True,
        )
        now = timezone.now()
        Movement.objects.create(
            vehicle=vehicle,
            driver_name="Carlos",
            destination="Obra Norte",
            departure_at=now,
            return_at=now,
            departure_km=100,
            return_km=140,
        )
        Movement.objects.create(
            vehicle=vehicle,
            driver_name="Carlos",
            destination="Obra Sur",
            departure_at=now,
            return_at=now,
            departure_km=140,
            return_km=160,
        )

        start, end = month_period(timezone.localdate().year, timezone.localdate().month)
        rows = period_report(start, end)
        row = next(row for row in rows if row["vehicle"].id == vehicle.id)
        destinations = {item["destination"]: item["km_total"] for item in row["destinations"]}

        self.assertEqual(destinations["Obra Norte"], 40)
        self.assertEqual(destinations["Obra Sur"], 20)
        self.assertEqual(destination_report(start, end)[0]["movement_count"], 1)


class AccessEntryTests(SeededCatalogTestCase):
    def test_access_entry_form_blocks_internal_vehicle(self):
        form = AccessEntryForm(
            data={
                "driver_custom": "Juan",
                "vehicle_text": "Saveiro AA033OY",
                "notes": "",
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("flota propia", str(form.errors["vehicle_text"]))

    def test_garita_can_register_external_access_without_vehicle_movement(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.post(
            "/entradas/",
            {
                "action": "access_entry",
                "driver_custom": "Visita",
                "vehicle_text": "Siena ABC123",
                "notes": "Proveedor",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(AccessEntry.objects.count(), 1)
        self.assertEqual(Movement.objects.count(), 0)
        entry = AccessEntry.objects.get()
        self.assertEqual(entry.driver_name, "Visita")
        self.assertEqual(entry.vehicle_text, "SIENA ABC123")
        self.assertEqual(entry.created_by_name, "Garita")

    def test_access_report_counts_external_entries(self):
        now = timezone.now()
        AccessEntry.objects.create(
            entered_at=now,
            driver_name="Visita",
            vehicle_text="Siena",
        )
        start, end = month_period(timezone.localdate().year, timezone.localdate().month)

        report = access_report(start, end)

        self.assertEqual(report["total_entries"], 1)
        self.assertEqual(report["vehicle_count"], 1)
        self.assertEqual(report["driver_count"], 1)

    def test_full_history_shows_access_exit_status_and_actions_for_admin(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        entered_at = timezone.now() - timedelta(hours=2)
        exited_at = timezone.now() - timedelta(hours=1)
        AccessEntry.objects.create(
            entered_at=entered_at,
            exited_at=exited_at,
            driver_name="Visita",
            vehicle_text="ABC123",
        )

        response = self.client.get("/historial-completo/")

        self.assertContains(response, "Acceso externo")
        self.assertContains(response, "Finalizado")
        self.assertContains(response, timezone.localtime(exited_at).strftime("%d/%m/%Y %H:%M"))
        self.assertContains(response, "Editar")
        self.assertContains(response, "Eliminar")


class SpreadsheetArchiveTests(SeededCatalogTestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()
        self.admin_user = AppUser.objects.get(name="Santiago")
        self.client.post(
            "/ingresar/",
            {"user_id": self.admin_user.pk, "password": "1573"},
        )

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_uploads_multiple_spreadsheets_and_lists_them(self):
        first = SimpleUploadedFile(
            "abril 2026.xlsx",
            b"not a real workbook but stored as an archive reference",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        second = SimpleUploadedFile(
            "agosto 2026.csv",
            b"vehiculo,viajes\nSAVEIRO,3\n",
            content_type="text/csv",
        )

        response = self.client.post(
            "/excel/subir/",
            {"files": [first, second], "notes": "Carga inicial"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(SpreadsheetArchive.objects.count(), 2)
        archive = SpreadsheetArchive.objects.get(original_name="agosto 2026.csv")
        self.assertEqual(archive.period_month, 8)
        self.assertEqual(archive.period_year, 2026)

        list_response = self.client.get("/excel/")
        self.assertContains(list_response, "agosto 2026.csv")

    def test_edits_spreadsheet_name_and_period(self):
        archive = SpreadsheetArchive.objects.create(
            title="abril 2026",
            original_name="abril 2026.csv",
            file=SimpleUploadedFile("abril 2026.csv", b"a,b\n1,2\n", content_type="text/csv"),
            extension=".csv",
            file_size=8,
            period_month=4,
            period_year=2026,
        )

        response = self.client.post(
            f"/excel/{archive.pk}/editar/",
            {
                "title": "Abril porteria",
                "period_month": 5,
                "period_year": 2026,
                "notes": "Actualizado",
            },
        )

        self.assertEqual(response.status_code, 302)
        archive.refresh_from_db()
        self.assertEqual(archive.title, "Abril porteria")
        self.assertEqual(archive.period_month, 5)
        self.assertEqual(archive.notes, "Actualizado")

    def test_deletes_spreadsheet_archive_and_file(self):
        archive = SpreadsheetArchive.objects.create(
            title="borrar",
            original_name="borrar.csv",
            file=SimpleUploadedFile("borrar.csv", b"a,b\n1,2\n", content_type="text/csv"),
            extension=".csv",
            file_size=8,
        )
        stored_path = archive.file.path

        response = self.client.post(f"/excel/{archive.pk}/eliminar/")

        self.assertEqual(response.status_code, 302)
        self.assertFalse(SpreadsheetArchive.objects.filter(pk=archive.pk).exists())
        self.assertFalse(Path(stored_path).exists())

    def test_import_history_page_loads(self):
        response = self.client.get("/excel/importar-historial/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Importar historial de Excel")
        self.assertContains(response, '<input type="hidden" name="action" value="import_safe">', html=True)

    def test_safe_import_button_creates_detected_movements(self):
        workbook = minimal_xlsx_bytes(
            "2",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Remito", "Obra"],
                ["07:30", "16:00", "Fernando. P", "SAVEIRO", "R-55", "Obra Norte"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="agosto",
            original_name="agosto.xlsx",
            file=SimpleUploadedFile(
                "agosto.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=8,
            period_year=2026,
        )

        response = self.client.post(
            "/excel/importar-historial/",
            {"action": "import_safe"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Importados 1 movimientos seguros")
        movement = Movement.objects.get(source_archive=archive)
        self.assertEqual(movement.vehicle.identifier, "AA033OY")
        self.assertEqual(movement.destination, "Obra Norte")
        self.assertEqual(movement.remittance_label, "R-55")

    def test_import_history_parses_archives_without_one_query_per_row(self):
        rows = [["Salida", "Entrada", "Nombre", "Vehiculo"]]
        rows.extend(["07:30", "16:00", "Juan", "FNZ"] for _ in range(25))
        SpreadsheetArchive.objects.create(
            title="Agosto",
            original_name="agosto.xlsx",
            file=SimpleUploadedFile("agosto.xlsx", minimal_xlsx_bytes("1", rows)),
            extension=".xlsx",
            file_size=1,
            period_month=8,
            period_year=2026,
        )

        with CaptureQueriesContext(connection) as queries:
            candidates = parse_all_archives()

        self.assertEqual(len(candidates), 25)
        self.assertLessEqual(len(queries), 5)

    def test_review_candidates_page_loads(self):
        response = self.client.get("/excel/revisar-coincidencias/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Revisar coincidencias")

    def test_review_candidate_import_redirects_to_index(self):
        response = self.client.post(
            "/excel/revisar-coincidencias/",
            {"action": "import_manual"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/")


class ExcelImportTests(SeededCatalogTestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_common_aliases_match_only_internal_fleet(self):
        aliases = build_alias_index()

        vehicle, score, match_kind = match_vehicle("Mercedes", aliases)
        self.assertEqual(vehicle.identifier, "AYH294")
        self.assertEqual(score, 100)
        self.assertEqual(match_kind, "alias")

        vehicle, score, match_kind = match_vehicle("cargo blanco", aliases)
        self.assertEqual(vehicle.identifier, "PCA499")
        self.assertEqual(score, 100)
        self.assertEqual(match_kind, "alias")

        vehicle, score, match_kind = match_vehicle("Siena", aliases)
        self.assertIsNone(vehicle)
        self.assertEqual(match_kind, "none")

    def test_typo_match_is_left_for_manual_review(self):
        aliases = build_alias_index()

        vehicle, score, match_kind = match_vehicle("FNZ886", aliases)

        self.assertEqual(vehicle.identifier, "FNZ887")
        self.assertEqual(match_kind, "fuzzy")
        self.assertGreaterEqual(score, 68)

    def test_return_time_before_departure_is_treated_as_next_day(self):
        departure_at = timezone.make_aware(datetime(2026, 4, 2, 20, 0))
        return_at = timezone.make_aware(datetime(2026, 4, 2, 7, 30))

        adjusted = adjust_return_datetime(departure_at, return_at)

        self.assertEqual(adjusted.day, 3)
        self.assertEqual(adjusted.hour, 7)
        self.assertEqual(adjusted.minute, 30)

    def test_missing_excel_times_import_as_day_usage(self):
        workbook = minimal_xlsx_bytes(
            "3",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Remito", "Obra"],
                ["", "", "Fernando. P", "SAVEIRO", "R-1", "Obra Norte"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )

        candidates = parse_archive(archive)

        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["status"], "safe")
        self.assertTrue(candidate["time_is_uncertain"])
        self.assertEqual(candidate["departure_label"], "03/04/2026")
        self.assertEqual(candidate["return_label"], "Uso del dia, sin horario")

        result = import_safe_candidates(candidates)

        self.assertEqual(result["created"], 1)
        movement = Movement.objects.get(source_archive=archive)
        self.assertTrue(movement.time_is_uncertain)
        self.assertEqual(movement.destination, "Obra Norte")
        self.assertEqual(timezone.localtime(movement.departure_at).date().isoformat(), "2026-04-03")
        self.assertIn("Horario sin certeza", movement.notes)

    def test_excel_observation_with_work_destination_moves_to_destination(self):
        workbook = minimal_xlsx_bytes(
            "4",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Observacion"],
                ["08:00", "09:00", "Fernando. P", "SAVEIRO", "Obra Sur"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )

        candidates = parse_archive(archive)
        candidate = candidates[0]

        self.assertEqual(candidate["destination"], "Obra Sur")
        self.assertEqual(candidate["notes"], "")

        result = import_safe_candidates(candidates)

        self.assertEqual(result["created"], 1)
        movement = Movement.objects.get(source_archive=archive)
        self.assertEqual(movement.destination, "Obra Sur")
        self.assertNotIn("Obra Sur", movement.notes)

    def test_excel_known_observation_destination_moves_to_destination(self):
        workbook = minimal_xlsx_bytes(
            "6",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Observacion"],
                ["08:00", "09:00", "Fernando. P", "SAVEIRO", "Canning, compras"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )

        candidates = parse_archive(archive)
        candidate = candidates[0]

        self.assertEqual(candidate["destination"], "Canning, compras")
        self.assertEqual(candidate["notes"], "")

        result = import_safe_candidates(candidates)

        self.assertEqual(result["created"], 1)
        movement = Movement.objects.get(source_archive=archive)
        self.assertEqual(movement.destination, "Canning, compras")
        self.assertNotIn("Canning, compras", movement.notes)

    def test_excel_additional_known_destination_moves_to_destination(self):
        workbook = minimal_xlsx_bytes(
            "7",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Observacion"],
                ["08:00", "09:00", "Fernando. P", "SAVEIRO", "Fincas"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )

        candidates = parse_archive(archive)
        candidate = candidates[0]

        self.assertEqual(candidate["destination"], "Fincas")
        self.assertEqual(candidate["notes"], "")

    def test_excel_city_observation_destination_moves_to_destination(self):
        workbook = minimal_xlsx_bytes(
            "8",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Observacion"],
                ["08:00", "09:00", "Fernando. P", "SAVEIRO", "Quilmes"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )

        candidate = parse_archive(archive)[0]

        self.assertEqual(candidate["destination"], "Quilmes")
        self.assertEqual(candidate["notes"], "")

    def test_excel_usage_observation_destination_moves_to_destination(self):
        workbook = minimal_xlsx_bytes(
            "8",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "Observacion"],
                ["08:00", "09:00", "Fernando. P", "SAVEIRO", "Busca Tosca, Trae Tosca"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )

        candidate = parse_archive(archive)[0]

        self.assertEqual(candidate["destination"], "Busca Tosca, Trae Tosca")
        self.assertEqual(candidate["notes"], "")

    def test_manual_import_keeps_row_with_invalid_km_without_breaking_transaction(self):
        workbook = minimal_xlsx_bytes(
            "5",
            [
                ["Salida", "Entrada", "Nombre", "Vehiculo", "KM Salida", "KM Entrada"],
                ["08:00", "09:00", "Fernando. P", "FNZ886", "1500", "1200"],
            ],
        )
        archive = SpreadsheetArchive.objects.create(
            title="abril",
            original_name="abril.xlsx",
            file=SimpleUploadedFile(
                "abril.xlsx",
                workbook,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            extension=".xlsx",
            file_size=len(workbook),
            period_month=4,
            period_year=2026,
        )
        candidates = parse_archive(archive)
        candidate = candidates[0]

        self.assertEqual(candidate["status"], "review")
        result = import_manual_candidates(candidates, {candidate["key"]: candidate["vehicle_id"]})

        self.assertEqual(result["created"], 1)
        movement = Movement.objects.get(source_archive=archive)
        self.assertIsNone(movement.departure_km)
        self.assertIsNone(movement.return_km)
        self.assertIsNone(movement.distance_km)
        self.assertIn("KM no importados por inconsistencia", movement.notes)


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class TollAndPdfReportTests(SeededCatalogTestCase):
    def login_admin(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        response = self.client.post("/ingresar/", {"user_id": user.pk})
        self.assertEqual(response.status_code, 302)

    def create_movement(self, **extra):
        vehicle = Vehicle.objects.get(identifier="AA033OY")
        now = timezone.now()
        values = {
            "vehicle": vehicle,
            "driver_name": "Fernando. P",
            "destination": "Galpón Principado",
            "departure_at": now,
            "return_at": now,
        }
        values.update(extra)
        return Movement.objects.create(**values)

    def test_toll_form_marks_movement_and_uses_sr_without_remittance(self):
        movement = self.create_movement()
        form = MovementTollForm(
            movement,
            data={"is_toll": "on", "toll_load": "Vacío, busca bobina", "remittances": ""},
        )

        self.assertTrue(form.is_valid())
        form.save(edited_by_name="Kevin")
        movement.refresh_from_db()

        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.toll_load, "Vacío, busca bobina")
        self.assertEqual(movement.remittance_label, "S/R")
        self.assertEqual(movement.last_edited_by_name, "Kevin")

    def test_toll_mark_is_an_instant_post_that_preserves_movement_details(self):
        self.login_admin()
        movement = self.create_movement(notes="Dato previo")
        movement.remittances.create(number="R-42")
        next_url = "/peajes/movimientos/?q=AA033OY"

        response = self.client.post(
            f"/peajes/movimientos/{movement.pk}/marcar/",
            {"next": next_url},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"ok": True, "movement_id": movement.pk, "value": "Peaje"},
        )
        movement.refresh_from_db()
        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.destination, "Galpón Principado")
        self.assertEqual(movement.notes, "Dato previo")
        self.assertEqual(movement.remittance_label, "R-42")
        self.assertEqual(movement.last_edited_by_name, "Kevin")

        repeated = self.client.post(
            f"/peajes/movimientos/{movement.pk}/marcar/",
            {"next": next_url},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(
            repeated.json(),
            {"ok": True, "already_marked": True, "value": "Peaje"},
        )

    def test_toll_mark_rejects_get_and_dashboard_switches_to_action_menu(self):
        self.login_admin()
        movement = self.create_movement()

        self.assertEqual(
            self.client.get(f"/peajes/movimientos/{movement.pk}/marcar/").status_code,
            405,
        )
        response = self.client.get("/peajes/")
        self.assertContains(response, "Marcar peaje")
        self.assertContains(response, "data-instant-post")

        self.client.post(f"/peajes/movimientos/{movement.pk}/marcar/")
        response = self.client.get("/peajes/")
        self.assertNotContains(response, ">Marcar peaje</button>")
        self.assertIn(movement, response.context["recent_tolls"])
        self.assertTrue(response.context["recent_tolls"][0].is_toll)
        self.assertContains(response, "Editar movimiento")
        self.assertContains(response, 'class="row-menu"')

    def test_toll_dashboard_keeps_only_five_recent_rows_per_section(self):
        self.login_admin()
        vehicle = Vehicle.objects.get(identifier="AA033OY")
        now = timezone.now()
        for index in range(7):
            Movement.objects.create(
                vehicle=vehicle,
                driver_name=f"Chofer {index}",
                departure_at=now - timedelta(days=index),
                return_at=now - timedelta(days=index),
                is_toll=True,
                toll_load=f"Carga {index}",
            )

        response = self.client.get("/peajes/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Últimos 5 movimientos")
        self.assertContains(response, "Carga 0")
        self.assertNotContains(response, "Carga 6")

    def test_toll_and_period_exports_return_pdf(self):
        self.login_admin()
        today = timezone.localdate()
        self.create_movement(is_toll=True, toll_load="Ladrillo 4 palets")
        member = StaffMember.objects.create(dni="99112233", full_name="María López")
        AttendanceDay.objects.create(
            staff_member=member,
            dni=member.dni,
            name_snapshot=member.full_name,
            work_date=today,
            entry_at=timezone.now(),
            exit_at=timezone.now(),
            status=AttendanceDay.COMPLETE,
        )

        for url in [
            f"/peajes/exportar-pdf/?period=monthly&date={today:%Y-%m-%d}",
            f"/reportes/vehiculos/exportar-pdf/?period=weekly&date={today:%Y-%m-%d}",
            f"/reportes/asistencia/exportar-pdf/?period=daily&date={today:%Y-%m-%d}",
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))

    @patch("flota.views.export_table_pdf")
    def test_attendance_pdf_can_filter_by_group(self, export_pdf):
        self.login_admin()
        today = timezone.localdate()
        obras = StaffGroup.objects.create(name="Obras")
        deposito = StaffGroup.objects.create(name="Depósito")
        for group, dni, name in [(obras, "100", "Ana Obras"), (deposito, "200", "Beto Depósito")]:
            member = StaffMember.objects.create(dni=dni, full_name=name, group=group)
            AttendanceDay.objects.create(
                staff_member=member,
                dni=member.dni,
                name_snapshot=member.full_name,
                work_date=today,
                entry_at=timezone.now(),
                exit_at=timezone.now(),
                status=AttendanceDay.COMPLETE,
            )
        export_pdf.return_value = HttpResponse("ok")

        response = self.client.get(
            f"/reportes/asistencia/exportar-pdf/?period=daily&date={today:%Y-%m-%d}&group={obras.pk}"
        )

        self.assertEqual(response.status_code, 200)
        rows = export_pdf.call_args.args[3]
        self.assertEqual([row[1] for row in rows], ["Ana Obras"])

    @patch("flota.views.export_table_pdf")
    def test_attendance_pdf_can_filter_by_multiple_staff_members(self, export_pdf):
        self.login_admin()
        today = timezone.localdate()
        selected_names = []
        selected_ids = []
        for index, name in enumerate(["Ana Obras", "Beto Depósito", "Carla Taller"], start=1):
            member = StaffMember.objects.create(dni=f"multi-{index}", full_name=name)
            AttendanceDay.objects.create(
                staff_member=member,
                dni=member.dni,
                name_snapshot=member.full_name,
                work_date=today,
                entry_at=timezone.now(),
                exit_at=timezone.now(),
                status=AttendanceDay.COMPLETE,
            )
            if name != "Beto Depósito":
                selected_ids.append(str(member.pk))
                selected_names.append(name)
        export_pdf.return_value = HttpResponse("ok")

        response = self.client.get(
            f"/reportes/asistencia/exportar-pdf/?period=daily&date={today:%Y-%m-%d}",
            {"period": "daily", "date": f"{today:%Y-%m-%d}", "staff": selected_ids},
        )

        self.assertEqual(response.status_code, 200)
        rows = export_pdf.call_args.args[3]
        self.assertCountEqual([row[1] for row in rows], selected_names)

    @patch("flota.views.export_table_pdf")
    def test_attendance_pdf_marks_estimated_exit_as_missing(self, export_pdf):
        self.login_admin()
        work_date = timezone.localdate()
        member = StaffMember.objects.create(dni="300", full_name="Brian Galeano")
        AttendanceDay.objects.create(
            staff_member=member,
            dni=member.dni,
            name_snapshot=member.full_name,
            work_date=work_date,
            entry_at=timezone.make_aware(datetime.combine(work_date, time(7, 17))),
            exit_at=timezone.make_aware(datetime.combine(work_date, time(16, 0))),
            status=AttendanceDay.COMPLETE,
            notes="Salida estimada automaticamente por falta de fichada.",
        )
        export_pdf.return_value = HttpResponse("ok")

        response = self.client.get(
            f"/reportes/asistencia/exportar-pdf/?period=daily&date={work_date:%Y-%m-%d}"
        )

        self.assertEqual(response.status_code, 200)
        rows = export_pdf.call_args.args[3]
        self.assertEqual(rows[0][4], "--")
        self.assertEqual(rows[0][5], "Falta salida")
        self.assertEqual(rows[0][6], "--")

    @patch("flota.views.export_table_pdf")
    def test_attendance_pdf_keeps_real_exit_time(self, export_pdf):
        self.login_admin()
        work_date = timezone.localdate()
        member = StaffMember.objects.create(dni="301", full_name="Salida Real")
        AttendanceDay.objects.create(
            staff_member=member,
            dni=member.dni,
            name_snapshot=member.full_name,
            work_date=work_date,
            entry_at=timezone.make_aware(datetime.combine(work_date, time(7, 17))),
            exit_at=timezone.make_aware(datetime.combine(work_date, time(16, 0))),
            status=AttendanceDay.COMPLETE,
        )
        export_pdf.return_value = HttpResponse("ok")

        response = self.client.get(
            f"/reportes/asistencia/exportar-pdf/?period=daily&date={work_date:%Y-%m-%d}"
        )

        self.assertEqual(response.status_code, 200)
        rows = export_pdf.call_args.args[3]
        self.assertEqual(rows[0][4], "16:00")
        self.assertEqual(rows[0][5], "Completo")

    @patch("flota.views.export_table_pdf")
    def test_attendance_pdf_orders_missing_exits_first_then_by_exit_time(self, export_pdf):
        self.login_admin()
        work_date = timezone.localdate()
        cases = [
            ("Alicia 16:02", "401", time(16, 2), ""),
            ("Brian sin salida", "402", time(16, 0), "Salida estimada automaticamente por falta de fichada."),
            ("Carlos 16:00", "403", time(16, 0), ""),
        ]
        for name, dni, exit_time, notes in cases:
            member = StaffMember.objects.create(dni=dni, full_name=name)
            AttendanceDay.objects.create(
                staff_member=member,
                dni=dni,
                name_snapshot=name,
                work_date=work_date,
                entry_at=timezone.make_aware(datetime.combine(work_date, time(7, 15))),
                exit_at=timezone.make_aware(datetime.combine(work_date, exit_time)),
                status=AttendanceDay.COMPLETE,
                notes=notes,
            )
        export_pdf.return_value = HttpResponse("ok")

        response = self.client.get(
            f"/reportes/asistencia/exportar-pdf/?period=daily&date={work_date:%Y-%m-%d}"
        )

        self.assertEqual(response.status_code, 200)
        rows = export_pdf.call_args.args[3]
        self.assertEqual(
            [(row[1], row[4]) for row in rows],
            [("Brian sin salida", "--"), ("Carlos 16:00", "16:00"), ("Alicia 16:02", "16:02")],
        )

    def test_daily_period_accepts_an_inclusive_date_range(self):
        request = RequestFactory().get("/reportes/asistencia/exportar-pdf/", {
            "period": "daily",
            "date_from": "2026-08-01",
            "date_to": "2026-08-15",
        })

        kind, _date, start, end, label = period_from_request(request)

        self.assertEqual(kind, "daily")
        self.assertEqual(timezone.localtime(start).date(), date(2026, 8, 1))
        self.assertEqual(timezone.localtime(end).date(), date(2026, 8, 16))
        self.assertEqual(label, "01/08/2026 al 15/08/2026")

    @patch("flota.views.export_vehicle_usage_pdf")
    def test_vehicle_usage_pdf_details_start_with_date_and_times(self, export_pdf):
        self.login_admin()
        departed_at = timezone.localtime(timezone.now()).replace(hour=7, minute=24, second=0, microsecond=0)
        self.create_movement(departure_at=departed_at, return_at=departed_at + timedelta(hours=4, minutes=46))
        export_pdf.return_value = HttpResponse("ok")

        response = self.client.get(f"/reportes/vehiculos/exportar-pdf/?period=monthly&month={departed_at.month}&year={departed_at.year}")

        self.assertEqual(response.status_code, 200)
        detail_rows = export_pdf.call_args.args[2]
        self.assertEqual(detail_rows[0][:3], [timezone.localtime(departed_at).strftime("%d/%m/%Y"), "07:24", "12:10"])


class UserAccessTests(SeededCatalogTestCase):
    def test_login_uses_port_layout_without_changing_user_forms(self):
        response = self.client.get("/ingresar/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Todo el trabajo,")
        self.assertContains(response, "Iniciar sesión")
        self.assertContains(response, "Seleccioná tu perfil para comenzar.")
        self.assertEqual(response.content.count(b"data-desktop-titlebar"), 1)
        self.assertEqual(response.content.count(b'name="user_id"'), AppUser.objects.filter(active=True).count())

    def test_login_rejects_wrong_password(self):
        user = AppUser.objects.get(name="Kevin")
        response = self.client.post(
            "/ingresar/",
            {"user_id": user.pk, "password": "0000"},
            follow=True,
        )

        self.assertContains(response, "La contraseña no es correcta", status_code=401)

    def test_garita_requires_password_and_is_denied_full_sections(self):
        user = AppUser.objects.get(name="Garita")
        blocked_response = self.client.post("/ingresar/", {"user_id": user.pk}, follow=True)
        self.assertContains(blocked_response, "La contraseña no es correcta", status_code=401)

        login_response = self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(self.client.get("/salidas/nueva/").status_code, 200)
        home_response = self.client.get("/")
        self.assertContains(home_response, "Últimos movimientos")
        self.assertContains(home_response, "Historial completo")
        history_response = self.client.get("/historial-completo/")
        self.assertEqual(history_response.status_code, 200)
        self.assertContains(history_response, "Historial completo")

        denied_response = self.client.get("/vehiculos/")
        self.assertEqual(denied_response.status_code, 403)
        self.assertContains(denied_response, "Acceso denegado", status_code=403)

    def test_full_history_combines_company_movements_and_access_entries(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.get(identifier="AA033OY")
        now = timezone.now()
        Movement.objects.create(
            vehicle=vehicle,
            driver_name="Fernando. P",
            departure_at=now - timedelta(hours=2),
            return_at=now - timedelta(hours=1),
        )
        AccessEntry.objects.create(
            driver_name="Proveedor",
            vehicle_text="Camion ABC123",
            entered_at=now,
            notes="Descarga",
        )

        response = self.client.get("/historial-completo/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SAVEIRO - AA033OY")
        self.assertContains(response, "CAMION ABC123")
        self.assertContains(response, "Acceso externo")

    def test_full_history_filters_by_date_vehicle_driver_and_created_worksite(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.create(name="FILTRO", identifier="FLT001", tracks_mileage=False)
        other_vehicle = Vehicle.objects.create(name="OTRO", identifier="FLT002", tracks_mileage=False)
        FrequentDriver.objects.create(name="Chofer filtrado")
        WorkSite.objects.create(name="Obra filtrada")
        selected_date = timezone.make_aware(datetime(2025, 4, 9, 8, 30))
        Movement.objects.create(
            vehicle=vehicle,
            driver_name="Chofer filtrado",
            destination="Obra filtrada",
            departure_at=selected_date,
            return_at=selected_date + timedelta(hours=1),
        )
        Movement.objects.create(
            vehicle=other_vehicle,
            driver_name="Chofer distinto",
            destination="Otra obra",
            departure_at=selected_date,
            return_at=selected_date + timedelta(hours=1),
        )
        AccessEntry.objects.create(driver_name="Chofer filtrado", vehicle_text="EXTERNO", entered_at=selected_date)

        response = self.client.get(
            "/historial-completo/",
            {
                "year": "2025",
                "month": "4",
                "day": "9",
                "vehicle": str(vehicle.pk),
                "driver": "Chofer filtrado",
                "worksite": "Obra filtrada",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "FILTRO - FLT001")
        self.assertContains(response, "Obra filtrada")
        self.assertEqual(len(response.context["activity_items"]), 1)
        self.assertEqual(response.context["activity_items"][0]["vehicle_label"], vehicle.display_name)

    def test_full_history_ignores_an_invalid_vehicle_filter(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/historial-completo/", {"vehicle": "invalido"})

        self.assertEqual(response.status_code, 200)

    def test_admin_can_change_own_password(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.post(
            "/mi-usuario/clave/",
            {
                "current_password": "1573",
                "new_password": "Nueva-clave-2468",
                "confirm_password": "Nueva-clave-2468",
            },
        )

        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.check_password("Nueva-clave-2468"))

    def test_admin_can_edit_and_delete_movement_from_app(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.create(
            name="EDITAR",
            identifier="EDT001",
            tracks_mileage=True,
            current_km=100,
        )
        movement = Movement.objects.create(
            vehicle=vehicle,
            driver_name="Original",
            departure_km=100,
        )

        edit_response = self.client.post(
            f"/movimientos/{movement.pk}/editar/",
            {
                "vehicle": vehicle.pk,
                "driver_name": "Corregido",
                "departure_at": local_datetime_for_test(movement.departure_at),
                "return_at": "",
                "departure_km": 101,
                "return_km": "",
                "remittances": "R-10",
                "notes": "Editado",
            },
        )

        self.assertEqual(edit_response.status_code, 302)
        movement.refresh_from_db()
        self.assertEqual(movement.driver_name, "Corregido")
        self.assertEqual(movement.departure_km, 101)
        self.assertEqual(movement.notes, "Editado")

        delete_response = self.client.post(
            f"/movimientos/{movement.pk}/eliminar/",
            {"delete_reason": "Error de carga"},
        )
        self.assertEqual(delete_response.status_code, 302)
        movement.refresh_from_db()
        self.assertTrue(movement.is_deleted)
        self.assertEqual(movement.delete_reason, "Error de carga")
        self.assertEqual(Notification.objects.count(), 2)
        self.assertEqual(Notification.objects.filter(movement=movement).count(), 2)

    def test_admin_can_restore_deleted_movement_from_notification(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.create(name="RESTAURAR", identifier="RST001", tracks_mileage=False)
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Chofer prueba")
        self.client.post(
            f"/movimientos/{movement.pk}/eliminar/",
            {"delete_reason": "Movimiento duplicado"},
        )
        notification = Notification.objects.get(recipient=user, movement=movement)

        list_response = self.client.get("/mi-usuario/notificaciones/")
        self.assertContains(list_response, "Ver detalles")
        self.assertContains(list_response, "Restaurar")
        self.assertContains(list_response, "Eliminar definitivamente")

        detail_response = self.client.get(f"/mi-usuario/notificaciones/{notification.pk}/")
        self.assertContains(detail_response, "Movimiento registrado")
        self.assertContains(detail_response, "Movimiento borrado")
        self.assertContains(detail_response, "Movimiento duplicado")
        self.assertContains(detail_response, vehicle.display_name)

        restore_response = self.client.post(
            f"/mi-usuario/notificaciones/{notification.pk}/restaurar/"
        )
        self.assertEqual(restore_response.status_code, 302)
        movement.refresh_from_db()
        notification.refresh_from_db()
        self.assertFalse(movement.is_deleted)
        self.assertIsNone(movement.deleted_at)
        self.assertEqual(notification.resolution, Notification.RESOLUTION_RESTORED)
        self.assertEqual(
            Notification.objects.filter(movement=movement, resolution=Notification.RESOLUTION_RESTORED).count(),
            2,
        )

    def test_admin_can_permanently_delete_movement_and_keep_audit_details(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.create(name="BORRADO", identifier="DEL001", tracks_mileage=False)
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Chofer prueba")
        movement_pk = movement.pk
        self.client.post(
            f"/movimientos/{movement.pk}/eliminar/",
            {"delete_reason": "Registro incorrecto"},
        )
        notification = Notification.objects.get(recipient=user, movement=movement)

        delete_response = self.client.post(
            f"/mi-usuario/notificaciones/{notification.pk}/eliminar-movimiento/"
        )
        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(Movement.objects.filter(pk=movement_pk).exists())
        notification.refresh_from_db()
        self.assertIsNone(notification.movement_id)
        self.assertEqual(notification.resolution, Notification.RESOLUTION_PURGED)
        self.assertEqual(notification.movement_snapshot["vehicle"], vehicle.display_name)
        self.assertEqual(notification.movement_snapshot["delete_reason"], "Registro incorrecto")

        detail_response = self.client.get(f"/mi-usuario/notificaciones/{notification.pk}/")
        self.assertContains(detail_response, "Eliminado definitivamente")
        self.assertContains(detail_response, vehicle.display_name)
        self.assertContains(detail_response, "Registro incorrecto")

    def test_restore_prevents_two_open_movements_for_the_same_vehicle(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.create(name="CONFLICTO", identifier="CNF001", tracks_mileage=False)
        deleted = Movement.objects.create(vehicle=vehicle, driver_name="Primero")
        self.client.post(f"/movimientos/{deleted.pk}/eliminar/", {"delete_reason": "Revisar"})
        notification = Notification.objects.get(recipient=user, movement=deleted)
        Movement.objects.create(vehicle=vehicle, driver_name="Segundo")

        response = self.client.post(
            f"/mi-usuario/notificaciones/{notification.pk}/restaurar/",
            follow=True,
        )
        self.assertContains(response, "el vehículo ya tiene otro movimiento abierto")
        deleted.refresh_from_db()
        self.assertTrue(deleted.is_deleted)

    def test_admin_can_manage_drivers_and_worksites_catalog(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        list_response = self.client.get("/choferes-obras/")
        self.assertContains(list_response, "Choferes y obras")

        create_response = self.client.post(
            "/obras/nueva/",
            {"name": "Obra Norte", "active": "on"},
        )

        self.assertEqual(create_response.status_code, 302)
        self.assertTrue(WorkSite.objects.filter(name="Obra Norte", active=True).exists())

    def test_catalog_suggests_frequent_destinations_and_can_add_them_as_worksites(self):
        user = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.get(identifier="AA033OY")
        now = timezone.now()
        for index in range(3):
            Movement.objects.create(
                vehicle=vehicle,
                driver_name="Chofer",
                destination="Destino recurrente QA",
                departure_at=now - timedelta(days=index),
                return_at=now - timedelta(days=index) + timedelta(hours=1),
            )

        list_response = self.client.get("/choferes-obras/")

        self.assertContains(list_response, "Destino recurrente QA")
        self.assertContains(list_response, "3 viajes")

        create_response = self.client.post(
            "/obras/nueva/",
            {"suggested_name": "Destino recurrente QA"},
            follow=True,
        )

        self.assertEqual(create_response.status_code, 200)
        self.assertTrue(WorkSite.objects.filter(name="Destino recurrente QA", active=True).exists())
        self.assertContains(create_response, "data-dismiss-message")
        self.assertContains(create_response, "3500")

    def test_garita_cannot_manage_drivers_and_worksites_catalog(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/choferes-obras/")

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Acceso denegado", status_code=403)

    def test_garita_can_edit_and_soft_delete_movement_and_admins_are_notified(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})
        vehicle = Vehicle.objects.create(name="CORREGIR", identifier="COR001", tracks_mileage=False)
        movement = Movement.objects.create(vehicle=vehicle, driver_name="Publico")

        edit_response = self.client.post(
            f"/movimientos/{movement.pk}/editar/",
            {
                "vehicle": vehicle.pk,
                "driver_name": "Corregido",
                "departure_at": local_datetime_for_test(movement.departure_at),
                "return_at": "",
                "departure_km": "",
                "return_km": "",
                "remittances": "",
                "notes": "",
            },
        )
        self.assertEqual(edit_response.status_code, 302)
        movement.refresh_from_db()
        self.assertEqual(movement.driver_name, "Corregido")
        self.assertEqual(movement.last_edited_by_name, "Garita")

        delete_response = self.client.post(
            f"/movimientos/{movement.pk}/eliminar/",
            {"delete_reason": "Carga duplicada"},
        )

        self.assertEqual(delete_response.status_code, 302)
        movement.refresh_from_db()
        self.assertTrue(movement.is_deleted)
        self.assertEqual(movement.deleted_by_name, "Garita")
        self.assertEqual(movement.delete_reason, "Carga duplicada")
        self.assertEqual(Notification.objects.count(), 4)

    def test_garita_is_denied_access_history(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/accesos/")

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Acceso denegado", status_code=403)

    def test_admin_can_read_notifications(self):
        user = AppUser.objects.get(name="Santiago")
        Notification.objects.create(
            recipient=user,
            title="Movimiento borrado",
            message="Revision pendiente",
            actor_name="Garita",
        )
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/mi-usuario/notificaciones/")
        self.assertContains(response, "Movimiento borrado")

        mark_response = self.client.post("/mi-usuario/notificaciones/")
        self.assertEqual(mark_response.status_code, 302)
        self.assertEqual(user.notifications.filter(read_at__isnull=True).count(), 0)

    def test_bell_popup_shows_last_five_and_link_to_all(self):
        user = AppUser.objects.get(name="Santiago")
        for number in range(7):
            Notification.objects.create(recipient=user, title=f"Aviso {number}", message="Detalle", actor_name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/")
        html = response.content.decode()
        panel = html[html.index('class="menu-panel notifications-panel"'):html.index("</details>", html.index("notifications-panel"))]
        self.assertEqual(panel.count('<a class="notification-peek'), 5)
        for number in range(2, 7):
            self.assertIn(f"Aviso {number}", panel)
        self.assertNotIn("Aviso 1<", panel)
        self.assertIn('href="/mi-usuario/notificaciones/"', panel)
        self.assertIn("Ver todas", panel)
        self.assertIn('id="action-icons"', html)
        self.assertIn('data-icon="eliminar"', html)

    def test_notification_icon_and_age(self):
        user = AppUser.objects.get(name="Santiago")
        borrado = Notification.objects.create(recipient=user, title="Movimiento borrado", message="x")
        editado = Notification.objects.create(recipient=user, title="Movimiento editado", message="x")
        otro = Notification.objects.create(recipient=user, title="Fichador", message="x")
        self.assertEqual((borrado.icon_name, editado.icon_name, otro.icon_name), ("eliminar", "editar", "campana"))
        self.assertEqual(otro.age_label, "Recién")

    def test_login_locks_after_repeated_wrong_passwords(self):
        user = AppUser.objects.get(name="Kevin")

        for _ in range(5):
            self.client.post("/ingresar/", {"user_id": user.pk, "password": "0000"})

        response = self.client.post(
            "/ingresar/",
            {"user_id": user.pk, "password": "1573"},
            follow=True,
        )

        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Demasiados intentos incorrectos", status_code=429)
        self.assertEqual(LoginAttempt.objects.filter(user=user, success=False).count(), 5)

    def test_garita_cannot_manage_users(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/usuarios/")

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Acceso denegado", status_code=403)

    def test_garita_cannot_change_password_directly(self):
        user = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

        response = self.client.get("/mi-usuario/clave/")

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Acceso denegado", status_code=403)

    def test_admin_can_create_user_with_password_and_photo(self):
        admin = AppUser.objects.get(name="Santiago")
        self.client.post("/ingresar/", {"user_id": admin.pk, "password": "1573"})

        response = self.client.post(
            "/usuarios/nuevo/",
            {
                "name": "Porteria 2",
                "role": AppUser.ROLE_OPERATOR,
                "requires_password": "on",
                "password": "Nueva-clave-4321",
                "confirm_password": "Nueva-clave-4321",
                "active": "on",
                "photo": SimpleUploadedFile("foto.png", b"\x89PNG\r\n\x1a\n" + b"imagen", content_type="image/png"),
            },
        )

        self.assertEqual(response.status_code, 302)
        user = AppUser.objects.get(name="Porteria 2")
        self.assertTrue(user.requires_password)
        self.assertTrue(user.check_password("Nueva-clave-4321"))
        self.assertTrue(user.photo.name)

    def test_admin_can_change_other_user_password(self):
        admin = AppUser.objects.get(name="Kevin")
        target = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": admin.pk, "password": "1573"})

        response = self.client.post(
            f"/usuarios/{target.pk}/editar/",
            {
                "name": target.name,
                "role": target.role,
                "requires_password": "on",
                "active": "on",
                "new_password": "Nueva-clave-2468",
                "confirm_password": "Nueva-clave-2468",
            },
        )

        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertTrue(target.check_password("Nueva-clave-2468"))

    def test_admin_can_disable_user_password_requirement(self):
        admin = AppUser.objects.get(name="Kevin")
        target = AppUser.objects.get(name="Garita")
        self.client.post("/ingresar/", {"user_id": admin.pk, "password": "1573"})

        response = self.client.post(f"/usuarios/{target.pk}/clave/")

        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertFalse(target.requires_password)

        self.client.get("/salir/")
        login_response = self.client.post("/ingresar/", {"user_id": target.pk})

        self.assertEqual(login_response.status_code, 302)


class AttendanceTests(TestCase):
    def login_admin(self):
        user = AppUser.objects.get(name="Kevin")
        self.client.post("/ingresar/", {"user_id": user.pk, "password": "1573"})

    def test_staff_list_upload_creates_personnel(self):
        self.login_admin()
        response = self.client.post(
            "/asistencia/personal/importar/",
            {
                "file": SimpleUploadedFile(
                    "personal.csv",
                    "DNI;Nombre\n12345678;Juan Perez\n87654321 Maria Lopez\n".encode("utf-8"),
                    content_type="text/csv",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(StaffMember.objects.filter(dni="12345678", full_name="Juan Perez").exists())
        self.assertTrue(StaffMember.objects.filter(dni="87654321", full_name="Maria Lopez").exists())

    def test_staff_form_accepts_short_clock_id_and_real_dni(self):
        self.login_admin()
        response = self.client.post(
            "/asistencia/personal/nuevo/",
            {
                "dni": "2",
                "document_number": "44169958",
                "full_name": "Santiago Ruiz",
                "active": "on",
                "notes": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            StaffMember.objects.filter(
                dni="2",
                document_number="44169958",
                full_name="Santiago Ruiz",
            ).exists()
        )

    def test_staff_list_upload_accepts_clock_id_name_and_real_dni(self):
        self.login_admin()
        response = self.client.post(
            "/asistencia/personal/importar/",
            {
                "file": SimpleUploadedFile(
                    "personal.csv",
                    "ID;Nombre;DNI\n2;Santiago Ruiz;44169958\n".encode("utf-8"),
                    content_type="text/csv",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            StaffMember.objects.filter(
                dni="2",
                document_number="44169958",
                full_name="Santiago Ruiz",
            ).exists()
        )

    def test_attendance_dat_upload_matches_short_clock_id(self):
        self.login_admin()
        StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 13/08/2026 06:12\n2 13/08/2026 16:03\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="2")
        self.assertEqual(day.display_name, "Santiago Ruiz")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)

    def test_staff_list_upload_ignores_attendance_dat_lines(self):
        self.login_admin()
        response = self.client.post(
            "/asistencia/personal/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"12345678\t2026-08-13 06:12:00\t1\t0\t1\t0\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(StaffMember.objects.filter(dni="12345678").exists())

    def test_staff_list_upload_deduplicates_same_dni_in_file(self):
        self.login_admin()
        response = self.client.post(
            "/asistencia/personal/importar/",
            {
                "file": SimpleUploadedFile(
                    "personal.csv",
                    "DNI;Nombre\n12345678;Juan Perez\n12345678;Juan Perez\n".encode("utf-8"),
                    content_type="text/csv",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(StaffMember.objects.filter(dni="12345678").count(), 1)

    def test_attendance_dat_upload_builds_daily_record(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"12345678 13/08/2026 06:12\n12345678 13/08/2026 16:03\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="12345678")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(timezone.localtime(day.entry_at).hour, 6)
        self.assertEqual(timezone.localtime(day.exit_at).hour, 16)
        self.assertEqual(AttendancePunch.objects.filter(dni="12345678").count(), 2)
        self.assertEqual(AttendanceImport.objects.count(), 1)

    def test_attendance_dat_upload_reads_leading_id_before_device_flags(self):
        self.login_admin()
        StaffMember.objects.create(dni="26841004", full_name="Fernando Pineda")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    (
                        b"26841004\t2026-08-13 07:24:06\t1\t0\t1\t0\n"
                        b"26841004\t2026-08-13 15:56:42\t1\t1\t1\t0\n"
                    ),
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendancePunch.objects.filter(dni="26841004").count(), 2)
        self.assertFalse(AttendancePunch.objects.filter(dni="1").exists())
        self.assertTrue(AttendanceDay.objects.filter(dni="26841004", staff_member__full_name="Fernando Pineda").exists())

    def test_attendance_import_prefers_longer_id_after_row_number_one(self):
        self.login_admin()
        StaffMember.objects.create(dni="26841004", full_name="Fernando Pineda")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"1\t26841004\t13/08/2026 07:24\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(AttendancePunch.objects.filter(dni="26841004").exists())
        self.assertFalse(AttendancePunch.objects.filter(dni="1").exists())

    def test_attendance_import_accepts_single_digit_id_one(self):
        parsed, skipped = parse_attendance_lines(b"1 13/08/2026 07:24\n")

        self.assertEqual(parsed[0]["dni"], "1")
        self.assertEqual(skipped, [])

    def test_attendance_dat_upload_builds_afternoon_shift(self):
        self.login_admin()
        StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 13/08/2026 16:02\n2 13/08/2026 22:05\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="2")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(timezone.localtime(day.entry_at).hour, 16)
        self.assertEqual(timezone.localtime(day.exit_at).hour, 22)

    def test_attendance_dat_upload_builds_night_shift_across_midnight(self):
        self.login_admin()
        StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 13/08/2026 22:00\n2 14/08/2026 06:03\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="2")
        self.assertEqual(day.work_date.isoformat(), "2026-08-13")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(timezone.localtime(day.entry_at).hour, 22)
        self.assertEqual(timezone.localtime(day.exit_at).hour, 6)

    def test_attendance_dat_upload_builds_saturday_24h_shift(self):
        self.login_admin()
        group = StaffGroup.objects.create(name="Obras")
        StaffMember.objects.create(
            dni="40932950",
            full_name="Kevin Ruiz",
            group=group,
            weekend_guard=True,
        )

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"40932950 15/08/2026 06:12\n40932950 16/08/2026 06:09\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="40932950")
        self.assertEqual(day.work_date.isoformat(), "2026-08-15")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(timezone.localtime(day.entry_at).day, 15)
        self.assertEqual(timezone.localtime(day.exit_at).day, 16)
        self.assertIn("24 hs", day.notes)

    def test_attendance_dat_upload_builds_sunday_24h_shift(self):
        self.login_admin()
        group = StaffGroup.objects.create(name="Guardia")
        StaffMember.objects.create(
            dni="42435058",
            full_name="Franco Peulich",
            group=group,
            weekend_guard=True,
        )

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"42435058 16/08/2026 07:10\n42435058 17/08/2026 07:05\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="42435058")
        self.assertEqual(day.work_date.isoformat(), "2026-08-16")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(timezone.localtime(day.entry_at).day, 16)
        self.assertEqual(timezone.localtime(day.exit_at).day, 17)
        self.assertIn("24 hs", day.notes)

    def test_attendance_dat_estimates_missing_weekend_24h_exit_at_same_time_next_day(self):
        self.login_admin()
        group = StaffGroup.objects.create(name="Obras")
        StaffMember.objects.create(
            dni="40932950",
            full_name="Kevin Ruiz",
            group=group,
            weekend_guard=True,
        )

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"40932950 15/08/2026 06:12\n40932950 16/08/2026 21:46\n40932950 17/08/2026 21:46\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        first_day = AttendanceDay.objects.get(dni="40932950", work_date="2026-08-15")
        self.assertEqual(timezone.localtime(first_day.exit_at).day, 16)
        self.assertEqual(timezone.localtime(first_day.exit_at).hour, 6)
        self.assertEqual(timezone.localtime(first_day.exit_at).minute, 0)
        self.assertIn("estimada", first_day.notes)

    def test_weekend_24h_shift_only_applies_to_secondary_guard_assignment(self):
        self.login_admin()
        StaffMember.objects.create(dni="40932950", full_name="Kevin Ruiz")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"40932950 15/08/2026 18:12\n40932950 16/08/2026 18:09\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        days = AttendanceDay.objects.filter(dni="40932950").order_by("work_date")
        self.assertEqual(days.count(), 2)
        self.assertNotIn("24 hs", " ".join(day.notes for day in days))

    def test_weekend_overtime_shift_still_works_outside_24h_group(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"12345678 15/08/2026 12:00\n12345678 15/08/2026 18:00\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="12345678")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertNotIn("24 hs", day.notes)

    def test_attendance_dat_estimates_missing_night_exit_before_next_normal_entry(self):
        self.login_admin()
        StaffMember.objects.create(
            dni="2",
            document_number="44169958",
            full_name="Santiago Ruiz",
            work_schedule=StaffMember.SCHEDULE_NIGHT_0710,
        )

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 13/08/2026 21:46\n2 14/08/2026 21:46\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        first_day = AttendanceDay.objects.get(dni="2", work_date="2026-08-13")
        second_day = AttendanceDay.objects.get(dni="2", work_date="2026-08-14")
        self.assertEqual(first_day.status, AttendanceDay.COMPLETE)
        self.assertEqual(timezone.localtime(first_day.entry_at).hour, 21)
        self.assertEqual(timezone.localtime(first_day.exit_at).hour, 7)
        self.assertIn("estimada", first_day.notes)
        self.assertEqual(second_day.status, AttendanceDay.MISSING_EXIT)
        self.assertEqual(timezone.localtime(second_day.entry_at).hour, 21)

    def test_attendance_dat_uses_late_non_entry_punch_as_delayed_exit(self):
        self.login_admin()
        StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 17/08/2026 06:00\n2 20/08/2026 13:20\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="2")
        self.assertEqual(day.work_date.isoformat(), "2026-08-17")
        # Un turno de tres días no se da por bueno: queda para revisar.
        self.assertEqual(day.status, AttendanceDay.REVIEW)
        self.assertEqual(timezone.localtime(day.entry_at).day, 17)
        self.assertEqual(timezone.localtime(day.exit_at).day, 20)
        self.assertIn("posterior", day.notes)
        self.assertIn("dudosas", day.notes)

    def test_attendance_dat_upload_reads_id_after_datetime(self):
        self.login_admin()
        StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz")

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2026-08-13 16:02:00 2\n2026-08-13 22:05:00 2\n",
                    content_type="text/plain",
                )
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="2")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(day.display_name, "Santiago Ruiz")

    def test_attendance_dat_upload_does_not_duplicate_existing_punches(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")
        raw_data = b"12345678 13/08/2026 06:12\n12345678 13/08/2026 16:03\n"

        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    raw_data,
                    content_type="text/plain",
                )
            },
        )
        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas-copia.dat",
                    raw_data,
                    content_type="text/plain",
                )
            },
            follow=True,
        )

        self.assertContains(response, "ya existentes")
        self.assertEqual(AttendanceImport.objects.count(), 2)
        self.assertEqual(AttendancePunch.objects.filter(dni="12345678").count(), 2)
        self.assertEqual(AttendanceDay.objects.filter(dni="12345678").count(), 1)
        latest_import = AttendanceImport.objects.order_by("-uploaded_at").first()
        self.assertEqual(latest_import.imported_punches, 0)
        self.assertEqual(latest_import.duplicate_punches, 2)

    def test_attendance_dat_upload_imports_only_new_rows_from_cumulative_export(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"12345678 13/08/2026 06:12\n12345678 13/08/2026 16:03\n",
                    content_type="text/plain",
                )
            },
        )

        response = self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    (
                        b"12345678 13/08/2026 06:12\n"
                        b"12345678 13/08/2026 16:03\n"
                        b"12345678 14/08/2026 06:20\n"
                        b"12345678 14/08/2026 16:00\n"
                    ),
                    content_type="text/plain",
                )
            },
            follow=True,
        )

        self.assertContains(response, "2 nuevas")
        self.assertContains(response, "2 ya existentes")
        self.assertEqual(AttendancePunch.objects.filter(dni="12345678").count(), 4)
        self.assertEqual(AttendanceDay.objects.filter(dni="12345678").count(), 2)

    def test_attendance_dat_marks_unknown_person(self):
        self.login_admin()
        response = self.client.post(
            "/asistencia/importar/",
            {
                "fallback_date": "2026-08-13",
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"87654321 0610\n",
                    content_type="text/plain",
                ),
            },
        )

        self.assertEqual(response.status_code, 302)
        day = AttendanceDay.objects.get(dni="87654321")
        self.assertEqual(day.status, AttendanceDay.UNKNOWN_PERSON)
        self.assertEqual(day.display_name, "ID sin cargar")

    def test_unknown_dni_can_be_named_after_dat_upload(self):
        self.login_admin()
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"87654321 13/08/2026 06:10\n87654321 13/08/2026 16:00\n",
                    content_type="text/plain",
                ),
            },
        )

        response = self.client.get("/asistencia/")
        self.assertContains(response, "87654321")
        self.assertContains(response, "Poner nombre")

        create_response = self.client.post(
            "/asistencia/personal/nuevo/?dni=87654321",
            {
                "dni": "87654321",
                "full_name": "Maria Lopez",
                "active": "on",
                "notes": "",
            },
        )

        self.assertEqual(create_response.status_code, 302)
        day = AttendanceDay.objects.get(dni="87654321")
        self.assertEqual(day.status, AttendanceDay.COMPLETE)
        self.assertEqual(day.display_name, "Maria Lopez")
        self.assertEqual(AttendancePunch.objects.filter(dni="87654321", staff_member__full_name="Maria Lopez").count(), 2)

    def test_staff_search_links_to_person_attendance_history(self):
        self.login_admin()
        member = StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz")
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 13/08/2026 06:12\n2 13/08/2026 16:03\n",
                    content_type="text/plain",
                )
            },
        )

        response = self.client.get("/asistencia/personal/?q=44169958")
        self.assertContains(response, "Santiago Ruiz")
        detail_response = self.client.get(f"/asistencia/personal/{member.pk}/")
        self.assertContains(detail_response, "Historial de asistencia")
        self.assertContains(detail_response, "13/08/2026")

    def test_staff_group_detail_filters_attendance(self):
        self.login_admin()
        group = StaffGroup.objects.create(name="Obra")
        member = StaffMember.objects.create(dni="2", document_number="44169958", full_name="Santiago Ruiz", group=group)
        other = StaffMember.objects.create(dni="3", document_number="40932950", full_name="Kevin Ruiz")
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"2 13/08/2026 06:12\n2 13/08/2026 16:03\n3 13/08/2026 06:20\n3 13/08/2026 16:00\n",
                    content_type="text/plain",
                )
            },
        )

        response = self.client.get(f"/asistencia/grupos/{group.pk}/")
        self.assertContains(response, member.full_name)
        self.assertNotContains(response, other.full_name)

    def test_legacy_24_hour_group_is_internal_and_cannot_be_recreated(self):
        self.login_admin()
        legacy_group = StaffGroup.objects.create(name="24hs")
        visible_group = StaffGroup.objects.create(name="Obras")

        group_response = self.client.get("/asistencia/grupos/")
        self.assertNotContains(group_response, legacy_group.name)
        self.assertContains(group_response, visible_group.name)

        staff_form_response = self.client.get("/asistencia/personal/nuevo/")
        self.assertNotContains(staff_form_response, f'value="{legacy_group.pk}"')
        self.assertContains(staff_form_response, f'value="{visible_group.pk}"')

        create_response = self.client.post(
            "/asistencia/grupos/nuevo/",
            {"name": "24 hs", "active": "on", "notes": ""},
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertContains(
            create_response,
            "Guardia 24 hs se asigna como opción secundaria desde la ficha de cada persona.",
        )
        self.assertEqual(StaffGroup.objects.filter(name="24 hs").count(), 0)

    def test_attendance_import_delete_keeps_historical_punches_and_days(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"12345678 13/08/2026 06:12\n12345678 13/08/2026 16:03\n",
                    content_type="text/plain",
                )
            },
        )
        attendance_import = AttendanceImport.objects.get()

        response = self.client.post(f"/asistencia/cargas/{attendance_import.pk}/eliminar/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceImport.objects.count(), 0)
        self.assertEqual(AttendancePunch.objects.count(), 2)
        self.assertEqual(AttendanceDay.objects.count(), 1)

    def test_attendance_dashboard_can_delete_import_without_new_urlconf(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"12345678 13/08/2026 06:12\n12345678 13/08/2026 16:03\n",
                    content_type="text/plain",
                )
            },
        )
        attendance_import = AttendanceImport.objects.get()

        response = self.client.post(
            "/asistencia/",
            {"action": "delete_import", "import_id": attendance_import.pk},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(AttendanceImport.objects.count(), 0)
        self.assertEqual(AttendancePunch.objects.count(), 2)
        self.assertEqual(AttendanceDay.objects.count(), 1)

    def test_staff_list_can_delete_staff_dni_and_only_its_attendance_records(self):
        self.login_admin()
        StaffMember.objects.create(dni="12345678", full_name="Juan Perez")
        StaffMember.objects.create(dni="87654321", full_name="Maria Lopez")
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    (
                        b"12345678 13/08/2026 06:12\n"
                        b"12345678 13/08/2026 16:03\n"
                        b"87654321 13/08/2026 06:15\n"
                        b"87654321 13/08/2026 16:00\n"
                    ),
                    content_type="text/plain",
                )
            },
        )
        attendance_import = AttendanceImport.objects.get()

        response = self.client.post(
            "/asistencia/personal/",
            {"action": "delete_dni", "dni": "12345678"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(StaffMember.objects.filter(dni="12345678").exists())
        self.assertEqual(AttendancePunch.objects.filter(dni="12345678").count(), 0)
        self.assertEqual(AttendanceDay.objects.filter(dni="12345678").count(), 0)
        self.assertTrue(StaffMember.objects.filter(dni="87654321").exists())
        self.assertEqual(AttendancePunch.objects.filter(dni="87654321").count(), 2)
        attendance_import.refresh_from_db()
        self.assertEqual(attendance_import.imported_punches, 2)

    def test_attendance_dashboard_can_delete_unknown_dni_records(self):
        self.login_admin()
        self.client.post(
            "/asistencia/importar/",
            {
                "file": SimpleUploadedFile(
                    "fichadas.dat",
                    b"87654321 13/08/2026 06:10\n87654321 13/08/2026 16:00\n",
                    content_type="text/plain",
                )
            },
        )
        attendance_import = AttendanceImport.objects.get()
        self.assertEqual(attendance_import.unknown_people, 1)

        response = self.client.post(
            "/asistencia/",
            {"action": "delete_dni", "dni": "87654321"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(StaffMember.objects.filter(dni="87654321").exists())
        self.assertEqual(AttendancePunch.objects.filter(dni="87654321").count(), 0)
        self.assertEqual(AttendanceDay.objects.filter(dni="87654321").count(), 0)
        attendance_import.refresh_from_db()
        self.assertEqual(attendance_import.imported_punches, 0)
        self.assertEqual(attendance_import.unknown_people, 0)


def local_datetime_for_test(value):
    return timezone.localtime(value).strftime("%Y-%m-%dT%H:%M")


def minimal_xlsx_bytes(sheet_name, rows):
    def column_name(index):
        name = ""
        while index:
            index, remainder = divmod(index - 1, 26)
            name = chr(ord("A") + remainder) + name
        return name

    row_xml = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row, start=1):
            if value in (None, ""):
                continue
            cell_ref = f"{column_name(column_index)}{row_index}"
            cells.append(
                f'<c r="{cell_ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
            )
        row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    worksheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml)}</sheetData>'
        "</worksheet>"
    )

    output = BytesIO()
    with zipfile.ZipFile(output, "w") as workbook:
        workbook.writestr("xl/workbook.xml", workbook_xml)
        workbook.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        workbook.writestr("xl/worksheets/sheet1.xml", worksheet_xml)
    return output.getvalue()
