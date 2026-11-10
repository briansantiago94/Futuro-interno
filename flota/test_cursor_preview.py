from unittest.mock import patch
from django.test import TestCase
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from .models import Movement, AccessEntry, Vehicle
from .views import ActivityFeed

class CursorPreviewTests(TestCase):
    def test_ties_and_strict_limits(self):
        vehicle = Vehicle.objects.create(name="Demo cursor", tracks_mileage=False)
        at = timezone.now()
        movement = Movement.objects.create(vehicle=vehicle, departure_at=at, driver_name="Demo")
        entry = AccessEntry.objects.create(pk=movement.pk, driver_name="Demo", vehicle_text="Demo", entered_at=at)
        movements, entries = Movement.objects.filter(pk=movement.pk), AccessEntry.objects.filter(pk=entry.pk)
        with patch.object(ActivityFeed, "PAGE_SIZE", 1), CaptureQueriesContext(connection) as queries:
            first, more, cursor = ActivityFeed(movements, entries).page()
            second, final_more, _ = ActivityFeed(movements, entries, cursor).page()
        self.assertEqual([first[0]["kind"], second[0]["kind"]], ["movement", "access"])
        self.assertTrue(more)
        self.assertFalse(final_more)
        self.assertTrue(all("OFFSET" not in q["sql"].upper() and "COUNT(" not in q["sql"].upper() for q in queries))
        self.assertTrue(any("LIMIT 2" in q["sql"].upper() for q in queries))

    def test_invalid_cursor(self):
        with self.assertRaises(ValueError):
            ActivityFeed(Movement.objects.all(), AccessEntry.objects.all(), "bad")
