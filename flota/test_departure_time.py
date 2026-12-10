from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import DepartureForm, EntryCloseForm
from .models import FrequentDriver, Movement, Vehicle


def at(hour, minute=0):
    """Hoy a la hora indicada, en hora local."""
    return timezone.localtime().replace(hour=hour, minute=minute, second=0, microsecond=0)


class LateDepartureTests(TestCase):
    """Salidas que se registran tarde: Garita puede cargar la hora real."""

    def setUp(self):
        self.vehicle = Vehicle.objects.create(name="SAVEIRO", identifier="AA000AA", tracks_mileage=True, current_km=1000)
        self.driver = FrequentDriver.objects.create(name="Carlos J")

    def departure(self, **extra):
        data = {"vehicle": self.vehicle.pk, "driver_choice": self.driver.pk, "departure_km": "1000"}
        data.update(extra)
        return DepartureForm(data=data)

    def test_without_time_uses_current_time(self):
        form = self.departure()
        self.assertTrue(form.is_valid(), form.errors)
        before = timezone.now()
        movement = form.save()
        self.assertGreaterEqual(movement.departure_at, before - timedelta(seconds=5))

    def test_earlier_time_is_saved_as_departure(self):
        with patch("django.utils.timezone.now", return_value=at(12, 0)):
            form = self.departure(departure_time="07:45")
            self.assertTrue(form.is_valid(), form.errors)
            movement = form.save()
        self.assertEqual(timezone.localtime(movement.departure_at).strftime("%H:%M"), "07:45")

    def test_future_time_is_rejected(self):
        with patch("django.utils.timezone.now", return_value=at(9, 0)):
            form = self.departure(departure_time="10:30")
            self.assertFalse(form.is_valid())
        self.assertIn("posterior a la hora actual", str(form.errors["departure_time"]))

    def test_time_before_last_return_is_rejected(self):
        with patch("django.utils.timezone.now", return_value=at(12, 0)):
            Movement.objects.create(
                vehicle=self.vehicle, driver_name="Otro", departure_at=at(7, 0), return_at=at(9, 30),
                departure_km=900, return_km=1000,
            )
            form = self.departure(departure_time="09:00")
            self.assertFalse(form.is_valid())
        self.assertIn("última entrada", str(form.errors["departure_time"]))


class QuickReturnWarningTests(TestCase):
    """Entrada a pocos minutos de la salida: se pide revisar la hora de salida."""

    def setUp(self):
        self.vehicle = Vehicle.objects.create(name="FIORINO", identifier="BB000BB", tracks_mileage=True, current_km=2000)

    def open_movement(self, minutes_ago):
        return Movement.objects.create(
            vehicle=self.vehicle, driver_name="Oscar C", departure_km=2000,
            departure_at=timezone.now() - timedelta(minutes=minutes_ago),
        )

    def test_entry_right_after_departure_asks_for_confirmation(self):
        movement = self.open_movement(1)
        form = EntryCloseForm(movement, data={"return_km": "2040"})
        self.assertFalse(form.is_valid())
        self.assertIn("hace 1 minuto", form.quick_return_warning)

    def test_confirming_saves_without_changing_departure(self):
        movement = self.open_movement(1)
        departure = movement.departure_at
        form = EntryCloseForm(movement, data={"return_km": "2040", "confirm_quick_return": "1"})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        movement.refresh_from_db()
        self.assertEqual(movement.departure_at, departure)
        self.assertIsNotNone(movement.return_at)

    def test_real_departure_time_corrects_the_trip(self):
        with patch("django.utils.timezone.now", return_value=at(12, 0)):
            movement = self.open_movement(1)
            form = EntryCloseForm(movement, data={"return_km": "2040", "departure_time": "08:15"})
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
        movement.refresh_from_db()
        self.assertEqual(timezone.localtime(movement.departure_at).strftime("%H:%M"), "08:15")
        self.assertEqual(movement.distance_km, 40)

    def test_normal_trip_has_no_warning(self):
        movement = self.open_movement(90)
        form = EntryCloseForm(movement, data={"return_km": "2040"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.quick_return_warning)
