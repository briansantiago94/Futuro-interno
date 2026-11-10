from datetime import timedelta
from unittest.mock import patch
from django.http import HttpResponse
from django.test import TestCase, RequestFactory
from django.utils import timezone
from django.db import connection
from django.test.utils import CaptureQueriesContext
from .models import Movement, Vehicle, WorkSite
from .views import recurrent_worksite_suggestions, toll_destination_totals, toll_pdf_export
from .reports import summarize_destinations, vehicle_stats
from .forms import recalculate_vehicle_current_km

class MultipleDestinationRegressionTests(TestCase):
    def setUp(self):
        self.vehicle = Vehicle.objects.create(name="MULTI", identifier="MULTI", tracks_mileage=True)
        self.at = timezone.now() - timedelta(hours=2)

    def movement(self, destination, **extra):
        return Movement.objects.create(vehicle=self.vehicle, driver_name="Prueba", departure_at=self.at, return_at=self.at + timedelta(hours=1), departure_km=100, return_km=140, destination=destination, **extra)

    def test_suggestions_split_and_deduplicate_lines(self):
        WorkSite.objects.create(name="Existente")
        self.movement("Existente\nNueva Norte\nNueva Sur\nNueva Norte")
        suggestions = recurrent_worksite_suggestions(100)
        self.assertEqual({row["name"]: row["count"] for row in suggestions}, {"Nueva Norte": 1, "Nueva Sur": 1})

    def test_tolls_only_count_configured_destinations_for_vehicle(self):
        north = WorkSite.objects.create(name="Norte")
        north.toll_vehicles.add(self.vehicle)
        WorkSite.objects.create(name="Sur")
        self.movement(" norte \nSur\nNORTE", is_toll=True)
        self.assertEqual(toll_destination_totals(Movement.objects.filter(is_toll=True)), [{"destination": "Norte", "total": 1}])

    def test_manual_tolls_keep_separate_normalized_destinations(self):
        WorkSite.objects.create(name="Sur")
        self.movement(" Manual   Uno \nsur\nManual Uno", is_toll=True)
        self.assertEqual({row["destination"]: row["total"] for row in toll_destination_totals(Movement.objects.all())}, {"Manual Uno": 1, "Sur": 1})

    def test_two_toll_destinations_are_counted_once_each(self):
        for name in ("Uno", "Dos"):
            site = WorkSite.objects.create(name=name)
            site.toll_vehicles.add(self.vehicle)
        self.movement("Uno\nDos", is_toll=True)
        self.assertEqual([row["total"] for row in toll_destination_totals(Movement.objects.all())], [1, 1])

    def test_destination_report_does_not_duplicate_vehicle_kilometers(self):
        movement = self.movement("Norte\nSur\nNorte")
        stats = vehicle_stats(self.vehicle, self.at - timedelta(days=1), self.at + timedelta(days=1), [movement])
        self.assertEqual(stats["km_total"], 40)
        self.assertEqual(stats["movement_count"], 1)
        self.assertEqual({row["destination"] for row in stats["destinations"]}, {"Norte", "Sur"})
        self.assertTrue(all(row["movement_count"] == 1 for row in stats["destinations"]))
        movement.destination = "\n  "
        self.assertEqual(summarize_destinations([movement])[0]["destination"], "Sin destino")

    @patch("flota.views.export_table_pdf", return_value=HttpResponse("PDF"))
    @patch("flota.views.toll_pdf_rows", return_value=[["fila"]])
    def test_toll_pdf_builds_rows_once(self, rows, pdf):
        request = RequestFactory().get("/peajes/exportar-pdf/", {"format": "pdf"})
        response = toll_pdf_export.__wrapped__(request)
        self.assertEqual(response.status_code, 200)
        rows.assert_called_once()
        pdf.assert_called_once()

    def test_kilometer_recalculation_does_not_fetch_unrelated_columns(self):
        self.movement("Norte\nSur")
        with CaptureQueriesContext(connection) as queries:
            recalculate_vehicle_current_km(self.vehicle)
        self.assertEqual(self.vehicle.current_km, 140)
        selects = [q["sql"] for q in queries if q["sql"].startswith("SELECT") and '"flota_movement"' in q["sql"]]
        self.assertEqual(len(selects), 1)
        self.assertNotIn('"notes"', selects[0])
