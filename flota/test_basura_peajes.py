from datetime import timedelta

from django.test import modify_settings
from django.urls import reverse
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .models import AppUser, Movement, Vehicle
from .tests import SeededCatalogTestCase


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class TollChipAndTrashDashboardTests(SeededCatalogTestCase):
    """Chip de peaje en los listados y página propia de Basura en Peajes y cargas."""

    def setUp(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        self.assertEqual(self.client.post("/ingresar/", {"user_id": user.pk}).status_code, 302)
        self.truck = Vehicle.objects.create(name="CAMION", identifier="BP000BP")
        self.pickup = Vehicle.objects.create(name="SAVEIRO", identifier="BP111BP")
        now = timezone.now()
        self.toll = Movement.objects.create(vehicle=self.truck, driver_name="Rudi", destination="Condo V",
                                            is_toll=True, departure_at=now - timedelta(hours=3), return_at=now - timedelta(hours=2))

    def test_toll_chip_in_full_history_and_porteria(self):
        for url in ("/historial-completo/", "/"):
            page = self.client.get(url).content.decode()
            self.assertIn('class="toll-tag"', page, url)

    def test_trash_dashboard_groups_by_worksite_and_vehicle(self):
        now = timezone.now()
        for vehicle, destination in ((self.truck, "Condo V"), (self.truck, "Condo V"), (self.pickup, "Obra Norte")):
            Movement.objects.create(vehicle=vehicle, driver_name="Rudi", destination=destination, has_trash=True,
                                    departure_at=now - timedelta(minutes=30), return_at=now)
        response = self.client.get(reverse("trash_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["trash_total"], 3)
        self.assertEqual(response.context["trash_vehicle_count"], 2)
        self.assertEqual(response.context["trash_destinations"][0], {"destination": "Condo V", "total": 2})
        self.assertContains(response, 'aria-current="page">Basura</a>')
        self.assertContains(response, "basura=1")

    def test_trash_dashboard_filters_by_vehicle(self):
        now = timezone.now()
        Movement.objects.create(vehicle=self.truck, driver_name="Rudi", has_trash=True, departure_at=now, return_at=now)
        Movement.objects.create(vehicle=self.pickup, driver_name="Rudi", has_trash=True, departure_at=now, return_at=now)
        response = self.client.get(reverse("trash_dashboard"), {"vehicle": self.pickup.pk})
        self.assertEqual(response.context["trash_total"], 1)

    def test_toll_dashboard_links_to_trash_tab(self):
        self.assertContains(self.client.get(reverse("toll_dashboard")), reverse("trash_dashboard"))
