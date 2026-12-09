from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from . import test_isolation
from .forms import sync_remittances
from .models import (
    AccessEntry, AppUser, AttendanceDay, Movement, MovementRemittance, StaffGroup, StaffMember, Vehicle,
)
from .permissions import ROUTES
from .services.paths import storage_dir
from .urls import urlpatterns
from .views import PAGE_SIZE, ActivityFeed, combined_activity


class AdminClientMixin:
    def setUp(self):
        self.admin = AppUser.objects.create(name="Admin limpieza", role=AppUser.ROLE_ADMIN, requires_password=False)
        self.assertEqual(self.client.post("/ingresar/", {"user_id": self.admin.pk}).status_code, 302)

    def create_movements(self, count, start=0, vehicle=None, **extra):
        vehicle = vehicle or Vehicle.objects.create(name=f"Camion limpieza {start}", tracks_mileage=False)
        now = timezone.now()
        movements = []
        for index in range(start, start + count):
            departure = now - timedelta(hours=3 * (index + 1))
            movements.append(Movement(
                vehicle=vehicle, driver_name=f"Chofer {index}", destination="Obra limpieza",
                departure_at=departure, return_at=departure + timedelta(hours=1), **extra,
            ))
        created = Movement.objects.bulk_create(movements)
        MovementRemittance.objects.bulk_create(
            [MovementRemittance(movement=movement, number=f"R{movement.pk}") for movement in created]
        )
        return created

    def query_count(self, url):
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return len(context.captured_queries)


class InvalidParametersTests(AdminClientMixin, TestCase):
    def test_non_numeric_or_impossible_values_do_not_fail(self):
        vehicle = Vehicle.objects.create(name="Camion parametros", tracks_mileage=False)
        urls = [
            "/historial/?year=abc", "/historial/?year=2025&month=13", "/historial/?vehicle=abc",
            "/historial/?year=99999&month=1", "/historial-completo/?year=99999&vehicle=abc&day=40",
            "/accesos/?year=abc", "/accesos/?year=2026&month=0", "/excel/?year=abc&month=xx",
            "/reportes/anual/?year=9999", "/reportes/mensual/?year=10000&month=1",
            "/reportes/accesos/anual/?year=0", "/hormigon/?year=99999", "/hormigon/historial/?month=ab",
            "/proveedores/?year=-1", "/proveedores/exportar-pdf/?year=99999",
            "/asistencia/?ver_carga=abc", "/asistencia/cargas/?pagina=abc",
            "/reportes/asistencia/exportar-pdf/?group=abc&staff=x",
            "/peajes/exportar-pdf/?period=daily&date_from=2025-02-30",
            "/reportes/vehiculos/exportar-pdf/?period=daily&date_from=9999-12-31",
            f"/reportes/vehiculo/{vehicle.pk}/?kind=monthly&month=13",
            f"/reportes/vehiculo/{vehicle.pk}/?kind=yearly&year=0",
            "/peajes/movimientos/?pagina=-4",
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertLess(self.client.get(url).status_code, 400)

    def test_invalid_vehicle_in_reports_menu_is_ignored(self):
        response = self.client.get("/reportes/?vehicle=abc&vehicle_period=monthly&month=3&year=2026")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/reportes/mensual/", response["Location"])

    def test_invalid_attendance_date_redirects_with_warning(self):
        response = self.client.get("/asistencia/?fecha=2025-02-30", follow=True)
        self.assertContains(response, "La fecha seleccionada no es válida")

    def test_login_with_non_numeric_user_is_not_found(self):
        self.client.post("/salir/")
        self.assertEqual(self.client.post("/ingresar/", {"user_id": "abc"}).status_code, 404)



class ActivityAndPaginationTests(AdminClientMixin, TestCase):
    def test_limited_activity_matches_the_full_ordering(self):
        vehicle = Vehicle.objects.create(name="Camion actividad", tracks_mileage=False)
        now = timezone.now()
        for index in range(6):
            Movement.objects.create(
                vehicle=vehicle, driver_name=f"Chofer {index}",
                departure_at=now - timedelta(hours=10 * index + 5),
                return_at=None if index == 0 else now - timedelta(hours=10 * index),
                is_deleted=index == 3, deleted_at=now - timedelta(minutes=30) if index == 3 else None,
            )
        for index in range(5):
            AccessEntry.objects.create(
                driver_name=f"Visita {index}", vehicle_text=f"EXT{index}",
                entered_at=now - timedelta(hours=7 * index + 1),
                exited_at=now - timedelta(hours=7 * index) if index % 2 else None,
            )
        full = [(item["kind"], item["pk"]) for item in combined_activity()]
        self.assertEqual(len(full), 11)
        for limit in (1, 5, 11, 20):
            self.assertEqual([(item["kind"], item["pk"]) for item in combined_activity(limit=limit)], full[:limit])
        feed = ActivityFeed(Movement.objects.all(), AccessEntry.objects.all())
        items, has_more, cursor = feed.page()
        self.assertEqual([(item["kind"], item["pk"]) for item in items], full)
        self.assertFalse(has_more)
        self.assertEqual(cursor, "")

    def test_history_is_paginated_and_keeps_filters(self):
        vehicle = Vehicle.objects.create(name="Camion paginas", tracks_mileage=False)
        self.create_movements(PAGE_SIZE + 5, vehicle=vehicle)
        first = self.client.get(f"/historial/?vehicle={vehicle.pk}")
        self.assertEqual(len(first.context["movements"]), PAGE_SIZE)
        self.assertContains(first, "Página 1 de 2")
        self.assertContains(first, f"?vehicle={vehicle.pk}&amp;pagina=2")
        second = self.client.get(f"/historial/?vehicle={vehicle.pk}&pagina=2")
        self.assertEqual(len(second.context["movements"]), 5)
        self.assertEqual(self.client.get("/historial/?pagina=abc").context["page_obj"].number, 1)

    def test_full_history_pages_cover_every_item_once(self):
        self.create_movements(ActivityFeed.PAGE_SIZE + 3)
        pages = [self.client.get("/historial-completo/")]
        pages.append(self.client.get("/historial-completo/", {"cursor": pages[0].context["next_cursor"]}))
        seen = [item["pk"] for page in pages for item in page.context["activity_items"]]
        self.assertEqual(len(seen), ActivityFeed.PAGE_SIZE + 3)
        self.assertEqual(len(set(seen)), ActivityFeed.PAGE_SIZE + 3)


class QueryCountTests(AdminClientMixin, TestCase):
    def test_index_queries_do_not_grow_with_history(self):
        self.create_movements(3)
        small = self.query_count("/")
        self.create_movements(60, start=3)
        with CaptureQueriesContext(connection) as context:
            self.client.get("/")
        self.assertEqual(len(context.captured_queries), small)
        # Los últimos movimientos se cortan en SQL, no después de cargar todo el historial.
        limited = [query["sql"] for query in context.captured_queries if "LIMIT 16" in query["sql"]]
        self.assertTrue(any('FROM "flota_movement"' in sql for sql in limited))
        self.assertTrue(any('FROM "flota_accessentry"' in sql for sql in limited))

    def test_toll_dashboard_does_not_query_remittances_per_row(self):
        self.create_movements(2, is_toll=True)
        small = self.query_count("/peajes/")
        self.create_movements(10, start=2, is_toll=True)
        self.assertEqual(self.query_count("/peajes/"), small)
        self.assertEqual(self.query_count("/peajes/movimientos/"), self.query_count("/peajes/movimientos/?only_tolls=1"))

    def test_remittance_label_uses_prefetched_rows(self):
        self.create_movements(4)
        movements = list(Movement.objects.prefetch_related("remittances"))
        with self.assertNumQueries(0):
            labels = [movement.remittance_label for movement in movements]
        self.assertTrue(all(label.startswith("R") for label in labels))

    def test_sync_remittances_refreshes_prefetched_rows(self):
        self.create_movements(1)
        movement = Movement.objects.prefetch_related("remittances").get()
        sync_remittances(movement, "A1, B2")
        self.assertEqual(movement.remittance_label, "A1, B2")


class AttendanceDashboardTests(AdminClientMixin, TestCase):
    def test_default_view_only_shows_today_punches_without_loading_history(self):
        group = StaffGroup.objects.create(name="Obrador")
        first = StaffMember.objects.create(dni="501", full_name="Ana Limpieza", group=group)
        second = StaffMember.objects.create(dni="502", full_name="Beto Limpieza", group=group)
        StaffMember.objects.create(dni="503", full_name="Caro Sin Fichadas", group=group)
        today = timezone.localdate()
        for offset in range(5):
            AttendanceDay.objects.create(staff_member=first, dni="501", work_date=today - timedelta(days=offset),
                entry_at=timezone.now() - timedelta(days=offset), status=AttendanceDay.MISSING_EXIT)
        AttendanceDay.objects.create(staff_member=second, dni="502", work_date=date(2026, 1, 5), status=AttendanceDay.MISSING_EXIT)

        with CaptureQueriesContext(connection) as context:
            response = self.client.get("/asistencia/")
        rows = {item["member"].dni: item["day"] for group_data in response.context["attendance_groups"] for item in group_data["members"]}
        self.assertEqual(rows["501"].work_date, today)
        self.assertEqual(set(rows), {"501"})
        self.assertEqual(response.context['selected_date'], today)

        AttendanceDay.objects.bulk_create([
            AttendanceDay(staff_member=second, dni="502", work_date=date(2025, 1, 1) + timedelta(days=offset), status=AttendanceDay.COMPLETE)
            for offset in range(200)
        ])
        self.assertEqual(self.query_count("/asistencia/"), len(context.captured_queries))


class CleanupGuardsTests(TestCase):
    def test_tests_write_to_a_temporary_data_directory(self):
        self.assertTrue(Path(settings.MEDIA_ROOT).is_relative_to(test_isolation.TEST_DATA_DIR))
        self.assertEqual(storage_dir(), test_isolation.TEST_DATA_DIR)

    def test_every_permission_route_matches_a_view(self):
        views = {pattern.callback.__name__ for pattern in urlpatterns}
        self.assertEqual(set(ROUTES) - views, set())
