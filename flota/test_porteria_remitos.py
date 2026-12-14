from datetime import timedelta

from django.test import modify_settings
from django.urls import reverse
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .models import AppUser, Movement, MovementRemittance, Vehicle
from .tests import SeededCatalogTestCase


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class PorteriaRemitosEditTests(SeededCatalogTestCase):
    """Portería: remitos en el historial y botón para editar un viaje en curso."""

    def setUp(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        self.assertEqual(self.client.post("/ingresar/", {"user_id": user.pk}).status_code, 302)
        self.vehicle = Vehicle.objects.create(name="CAMION", identifier="RM000RM")

    def test_feed_shows_remittance_numbers_of_finished_trip(self):
        now = timezone.now()
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Chofer Remito",
                                           departure_at=now - timedelta(hours=3), return_at=now - timedelta(hours=1))
        MovementRemittance.objects.create(movement=movement, number="R-4521")
        MovementRemittance.objects.create(movement=movement, number="R-4522")
        page = self.client.get("/").content.decode()
        feed = page[page.index("Últimos movimientos"):]
        self.assertIn('<span class="tag">R-4521</span>', feed)
        self.assertIn('<span class="tag">R-4522</span>', feed)

    def test_trip_in_progress_has_edit_button_after_entry(self):
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Chofer Afuera",
                                           departure_at=timezone.now() - timedelta(hours=1))
        page = self.client.get("/").content.decode()
        entry = page.index(f'href="{reverse("entry_close", args=[movement.pk])}"')
        edit = page.index(f'href="{reverse("movement_edit", args=[movement.pk])}?next=')
        self.assertLess(entry, edit)
        self.assertIn('aria-label="Editar viaje de CAMION"', page[edit:edit + 300])
