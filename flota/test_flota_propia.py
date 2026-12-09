import importlib
from datetime import datetime

from django.apps import apps
from django.test import TestCase
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import (
    EXTERNAL_CONFIRM_LABEL,
    AccessEntryEditForm,
    AccessEntryForm,
    MovementTollForm,
    find_internal_vehicle_match,
)
from .models import AccessEntry, AppUser, Movement, MovementRemittance, Vehicle, VehicleAlias
from .reports import month_period
from .views import toll_pdf_rows


SEEDED_GENERIC_ALIASES = ["CARGO", "RETRO", "MERCEDES", "TRACTOR", "RANGER", "FIORINO", "GOL"]


def long_text(base, length=200):
    text = base
    while len(text) < length:
        text = f"{text} {base}"
    return text[:length].rstrip().ljust(length, "X")


def access_data(vehicle_text, **extra):
    return {"driver_custom": "Chofer externo", "vehicle_text": vehicle_text, "notes": "", **extra}


class SeededFleetTestCase(TestCase):
    """La flota y los alias que siembran las migraciones 0002 y 0006."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        importlib.import_module("flota.migrations.0002_seed_initial_vehicles").seed_initial_vehicles(apps, None)
        importlib.import_module("flota.migrations.0006_vehiclealias_movement_source_archive_and_more").seed_vehicle_aliases(apps, None)
        cls.cargo = Vehicle.objects.get(identifier="PCA499")
        cls.mercedes = Vehicle.objects.get(identifier="AYH294")
        cls.ranger = Vehicle.objects.get(identifier="AB672BR")
        cls.tractor = Vehicle.objects.get(identifier="VIAL6427")

    def login(self, name="Kevin"):
        user = AppUser.objects.get(name=name)
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        response = self.client.post("/ingresar/", {"user_id": user.pk})
        self.assertEqual(response.status_code, 302)
        return user


class InternalVehicleMatchTests(SeededFleetTestCase):
    def test_generic_aliases_come_from_the_migrations(self):
        seeded = set(VehicleAlias.objects.filter(active=True).values_list("alias", flat=True))
        self.assertTrue(set(SEEDED_GENERIC_ALIASES) <= seeded)

    def test_aliases_inside_other_words_are_external(self):
        texts = [
            "Flete de mudanza con encargo de materiales de Pinturerias Rex",
            "Retroexcavadora alquilada de Vial Norte SA para zanjeo de la obra",
            "Semirremolque de Logística Andina con tractorista propio",
            "Camión Mercedesbenz de reparto, dos rangers de la cooperativa",
            "Golf gris de la inspección municipal",
            "Miniretroexcavadora de Alquileres Vial",
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(find_internal_vehicle_match(text))
                form = AccessEntryForm(data=access_data(long_text(text)))
                self.assertTrue(form.is_valid(), form.errors)
                self.assertIsNone(form.internal_vehicle_match)

    def test_long_external_texts_of_200_characters_are_saved(self):
        text = long_text("Camión volcador de Transportes del Sur con encargo de arena, retroexcavadora en batea y acoplado")
        self.assertEqual(len(text), 200)
        form = AccessEntryForm(data=access_data(text))
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        entry.refresh_from_db()
        self.assertEqual(len(entry.vehicle_text), 200)

    def test_same_text_as_a_name_plate_or_alias_is_a_match(self):
        cases = {
            "Ranger": (self.ranger, "RANGER"),
            "cargo b": (self.cargo, "CARGO B"),
            "pca-499": (self.cargo, "PCA499"),
            "Mercedez": (self.mercedes, "MERCEDEZ"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(find_internal_vehicle_match(text), expected)

    def test_plate_as_whole_word_is_found_inside_long_texts(self):
        cases = {
            "Camioneta blanca AB 672 BR del obrador, vuelve con herramientas": (self.ranger, "AB672BR"),
            "Equipo vial-6427 con acoplado": (self.tractor, "VIAL6427"),
            "Camión Mercedes AYH294 de reparto": (self.mercedes, "AYH294"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(find_internal_vehicle_match(long_text(text)), expected)

    def test_plate_inside_a_longer_code_is_not_a_match(self):
        for text in ["Remito XAB672BR9 de Corralón Norte", "Pedido PCA4990 de hierros", "Ticket AYH2945"]:
            with self.subTest(text=text):
                self.assertIsNone(find_internal_vehicle_match(text))

    def test_model_names_inside_long_texts_are_external(self):
        # El reclamo original: descripciones largas y normales no se podían guardar.
        texts = [
            "Camión Mercedes de Transportes del Sur",
            "Corralón San Martín a cargo de José Pérez",
            "Semirremolque con tractor Scania de Logística Andina",
            "Camioneta Ford Ranger del inspector municipal",
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(find_internal_vehicle_match(long_text(text)))
                form = AccessEntryForm(data=access_data(long_text(text)))
                self.assertTrue(form.is_valid(), form.errors)


class AccessEntryConfirmationTests(SeededFleetTestCase):
    def test_match_names_the_vehicle_and_offers_the_confirmation(self):
        text = long_text("Camión Mercedes AYH294 de Transportes del Sur con cemento para la obra del barrio")
        form = AccessEntryForm(data=access_data(text))
        self.assertFalse(form.is_valid())
        message = form.errors["vehicle_text"][0]
        self.assertIn(self.mercedes.display_name, message)
        self.assertIn("flota propia", message)
        self.assertIn(EXTERNAL_CONFIRM_LABEL, message)
        self.assertEqual(form.internal_vehicle_match, (self.mercedes, "AYH294"))

    def test_confirmation_saves_long_text_that_matches(self):
        text = long_text("Corralón San Martín con el camión PCA 499 prestado, trae hierros del 8 y del 10 para la losa")
        form = AccessEntryForm(data=access_data(text, external_confirmed="on"))
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertEqual(entry.vehicle_text, text.upper())
        self.assertEqual(len(entry.vehicle_text), 200)

    def test_confirmation_does_not_skip_other_errors(self):
        form = AccessEntryForm(data=access_data("Ranger", external_confirmed="on", driver_custom=""))
        self.assertFalse(form.is_valid())
        self.assertNotIn("vehicle_text", form.errors)
        self.assertIn("driver_choice", form.errors)
        self.assertEqual(form.internal_vehicle_match, (self.ranger, "RANGER"))

    def test_entry_page_shows_the_checkbox_only_after_a_match_and_then_saves(self):
        self.login("Kevin")
        response = self.client.get("/entradas/")
        self.assertNotContains(response, 'name="external_confirmed"')

        text = long_text("Camioneta Ford Ranger AB672BR del inspector municipal con acta de inspección de la obra")
        data = {"action": "access_entry", **access_data(text)}
        response = self.client.post("/entradas/", data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AccessEntry.objects.count(), 0)
        self.assertContains(response, 'name="external_confirmed"')
        self.assertContains(response, EXTERNAL_CONFIRM_LABEL)
        self.assertContains(response, f"Marcalo si no es {self.ranger.display_name}")

        response = self.client.post("/entradas/", {**data, "external_confirmed": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AccessEntry.objects.get().vehicle_text, text.upper())

    def test_external_text_without_match_saves_without_confirmation(self):
        self.login("Kevin")
        response = self.client.post(
            "/entradas/",
            {"action": "access_entry", **access_data(long_text("Flete con encargo de Retroexcavadoras del Norte"))},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AccessEntry.objects.count(), 1)


class AccessEntryEditConfirmationTests(SeededFleetTestCase):
    def setUp(self):
        self.entry = AccessEntry.objects.create(driver_name="Visita", vehicle_text="Siena gris de la visita")

    def edit_data(self, vehicle_text, **extra):
        return {
            "entered_at": timezone.localtime(self.entry.entered_at).strftime("%Y-%m-%dT%H:%M"),
            "exited_at": "",
            "driver_name": "Visita",
            "vehicle_text": vehicle_text,
            "notes": "",
            **extra,
        }

    def test_edit_to_a_matching_text_asks_for_confirmation(self):
        form = AccessEntryEditForm(data=self.edit_data("Semirremolque con equipo VIAL 6427"), instance=self.entry)
        self.assertFalse(form.is_valid())
        self.assertIn(self.tractor.display_name, form.errors["vehicle_text"][0])

        form = AccessEntryEditForm(
            data=self.edit_data("Semirremolque con equipo VIAL 6427", external_confirmed="on"),
            instance=self.entry,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.vehicle_text, "SEMIRREMOLQUE CON EQUIPO VIAL 6427")

    def test_saved_text_that_matches_can_be_edited_without_confirming_again(self):
        self.entry.vehicle_text = long_text("Camión Mercedes AYH294 de Transportes del Sur")
        self.entry.save()
        form = AccessEntryEditForm(data=self.edit_data(self.entry.vehicle_text.lower(), notes="Salió tarde"), instance=self.entry)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.internal_vehicle_match)

    def test_edit_page_shows_the_checkbox_after_a_match(self):
        self.login("Kevin")
        url = f"/accesos/{self.entry.pk}/editar/"
        response = self.client.get(url)
        self.assertNotContains(response, 'name="external_confirmed"')

        response = self.client.post(url, self.edit_data("Camión Ford Ranger AB 672 BR"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="external_confirmed"')
        self.assertContains(response, f"Coincide con {self.ranger.display_name}, de la flota propia. Si es externo")

        response = self.client.post(url, self.edit_data("Camión Ford Ranger AB 672 BR", external_confirmed="on"))
        self.assertEqual(response.status_code, 302)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.vehicle_text, "CAMIÓN FORD RANGER AB 672 BR")


class EmptyValuesAndClippingTests(SeededFleetTestCase):
    def setUp(self):
        moment = timezone.make_aware(datetime(2026, 9, 21, 9))
        self.with_remittances = Movement.objects.create(
            vehicle=self.ranger, driver_name="Carlos", destination="Colegio San José",
            departure_at=moment, return_at=moment, is_toll=True, toll_load="Busca bobina",
        )
        MovementRemittance.objects.create(movement=self.with_remittances, number="R-0001")
        MovementRemittance.objects.create(movement=self.with_remittances, number="R-0002")
        self.empty = Movement.objects.create(
            vehicle=self.cargo, driver_name="Juan", destination="Obra Norte",
            departure_at=moment, return_at=moment, is_toll=True,
        )

    def test_toll_screens_show_remittances_as_tags_and_a_dash_when_empty(self):
        self.login("Kevin")
        for url in ["/peajes/", "/peajes/movimientos/", "/peajes/movimientos/?only_tolls=1"]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, '<span class="tag">R-0001</span><span class="tag">R-0002</span>', html=False)
                self.assertNotContains(response, "S/R</span>")
                self.assertNotContains(response, "Sin detalle")
                self.assertContains(response, '<td data-label="Remito"><div>—</div></td>', html=False)
                self.assertContains(response, '<td data-label="Carga">—</td>', html=False)

    def test_pdf_keeps_its_own_empty_labels(self):
        rows = toll_pdf_rows(*month_period(2026, 9))
        by_driver = {row[4]: row for row in rows}
        self.assertEqual(by_driver["Juan"][2], "S/R")
        self.assertEqual(by_driver["Juan"][5], "Sin detalle")
        self.assertEqual(by_driver["Carlos"][2], "R-0001, R-0002")

    def test_toll_form_hint_matches_the_screen(self):
        form = MovementTollForm(self.empty)
        self.assertNotIn("S/R", form["remittances"].as_widget())
        self.assertIn("PDF", form.fields["remittances"].help_text)

    def test_history_keeps_recorded_km_after_the_vehicle_stops_tracking(self):
        Vehicle.objects.filter(pk=self.ranger.pk).update(tracks_mileage=True, uses_estimated_distance=False)
        moment = timezone.make_aware(datetime(2026, 9, 22, 8))
        Movement.objects.create(
            vehicle=Vehicle.objects.get(pk=self.ranger.pk), driver_name="Mario", destination="Planta Norte",
            departure_at=moment, return_at=moment, departure_km=85982, return_km=86055,
        )
        Vehicle.objects.filter(pk=self.ranger.pk).update(tracks_mileage=False)
        self.login("Kevin")
        for url in ["/historial/", "/historial-completo/"]:
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), "73 km")

    def test_full_history_keeps_the_external_plate_visible(self):
        text = "CAMIONETA PROVEEDOR ELÉCTRICO AB512CD DE LUMINOTECNIA DEL SUR"
        AccessEntry.objects.create(driver_name="Visita", vehicle_text=text)
        self.login("Kevin")
        for url in ["/", "/historial-completo/"]:
            with self.subTest(url=url):
                response = self.client.get(url)
                # En Portería el acceso abierto va en "Afuera ahora"; en el historial, en la tabla.
                expected = f'<strong class="text-clip" title="{text}">' if url == "/" else f'<strong class="text-clip wide" title="{text}">'
                self.assertContains(response, expected, html=False)
