import json
import uuid
from datetime import timedelta

from django.test import Client, modify_settings
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .models import AppUser, FrequentDriver, Movement, Notification, OfflineSubmission, Vehicle, WorkSite
from .tests import SeededCatalogTestCase

SUBMIT = "/api/porteria/sin-conexion/enviar"
SNAPSHOT = "/api/porteria/sin-conexion/datos"


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class OfflinePorteriaTests(SeededCatalogTestCase):
    """Portería sin conexión: registros guardados en el equipo y enviados al volver internet."""

    def setUp(self):
        self.user = AppUser.objects.get(name="Kevin")
        self.user.requires_password = False
        self.user.save(update_fields=["requires_password"])
        self.client = Client(enforce_csrf_checks=True)
        self.client.get("/ingresar/")
        self.client.post("/ingresar/", {"user_id": self.user.pk, "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value})
        self.vehicle = Vehicle.objects.create(name="CAMION", identifier="SC000SC", tracks_mileage=True, current_km=1000)
        self.driver = FrequentDriver.objects.create(name="Chofer Sin Conexion")

    def csrf(self):
        return self.client.get(SNAPSHOT).json()["csrf"]

    def send(self, payload, csrf=None):
        return self.client.post(SUBMIT, json.dumps(payload), content_type="application/json",
                                HTTP_X_CSRFTOKEN=csrf or self.csrf())

    def departure(self, **overrides):
        payload = {
            "id": str(uuid.uuid4()), "kind": "departure", "offline": True, "device": "PC Windows AB12",
            "occurred_at": (timezone.now() - timedelta(minutes=20)).isoformat(),
            "fields": {"vehicle": str(self.vehicle.pk), "driver_choice": str(self.driver.pk), "departure_km": "1010",
                       "remittances": ["r-100", "R-101"], "has_trash": True},
        }
        payload.update(overrides)
        return payload

    def test_snapshot_has_catalogs_open_trips_and_csrf(self):
        Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_km=1000, departure_at=timezone.now())
        data = self.client.get(SNAPSHOT).json()
        self.assertTrue(data["csrf"])
        self.assertTrue(data["user"]["can_depart"])
        self.assertIn(self.vehicle.pk, [vehicle["id"] for vehicle in data["vehicles"]])
        self.assertIn("Chofer Sin Conexion", [driver["name"] for driver in data["drivers"]])
        self.assertEqual(data["open"][0]["vehicle_id"], self.vehicle.pk)

    def test_snapshot_requires_session(self):
        response = Client().get(SNAPSHOT)
        self.assertNotEqual(response.status_code, 200)

    def test_departure_keeps_real_time_and_marks_offline(self):
        payload = self.departure()
        response = self.send(payload)
        self.assertEqual(response.status_code, 200, response.content)
        movement = Movement.objects.get(pk=response.json()["movement"])
        self.assertTrue(movement.loaded_offline)
        self.assertTrue(movement.has_trash)
        self.assertEqual(movement.departure_km, 1010)
        self.assertAlmostEqual(movement.departure_at.timestamp(),
                               timezone.datetime.fromisoformat(payload["occurred_at"]).timestamp(), delta=1)
        self.assertEqual(sorted(movement.remittances.values_list("number", flat=True)), ["R-100", "R-101"])
        submission = OfflineSubmission.objects.get(client_id=payload["id"])
        self.assertEqual(submission.device, "PC Windows AB12")

    def test_repeated_submission_is_not_duplicated(self):
        payload = self.departure()
        csrf = self.csrf()
        first = self.send(payload, csrf)
        second = self.send(payload, csrf)
        self.assertEqual(second.json()["status"], "duplicate")
        self.assertEqual(second.json()["movement"], first.json()["movement"])
        self.assertEqual(Movement.objects.filter(vehicle=self.vehicle).count(), 1)

    def test_entry_of_offline_departure_uses_its_reference(self):
        csrf = self.csrf()
        departure = self.departure()
        self.send(departure, csrf)
        entry = {"id": str(uuid.uuid4()), "kind": "entry", "offline": True, "departure_ref": departure["id"],
                 "occurred_at": (timezone.now() - timedelta(minutes=5)).isoformat(),
                 "fields": {"return_km": "1050", "remittances": ["R-100"], "has_trash": False}}
        response = self.send(entry, csrf)
        self.assertEqual(response.status_code, 200, response.content)
        movement = Movement.objects.get(vehicle=self.vehicle)
        self.assertFalse(movement.is_open)
        self.assertEqual(movement.return_km, 1050)
        self.assertEqual(self.vehicle.__class__.objects.get(pk=self.vehicle.pk).current_km, 1050)
        self.assertLess(movement.return_at, timezone.now() - timedelta(minutes=4))

    def test_entry_by_movement_never_ends_before_its_departure(self):
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_km=1000,
                                           departure_at=timezone.now() - timedelta(minutes=10))
        entry = {"id": str(uuid.uuid4()), "kind": "entry", "offline": True, "movement_pk": movement.pk,
                 "occurred_at": (timezone.now() - timedelta(hours=1)).isoformat(), "fields": {"return_km": "1020"}}
        self.assertEqual(self.send(entry).status_code, 200)
        movement.refresh_from_db()
        self.assertEqual(movement.return_at, movement.departure_at)
        self.assertTrue(movement.time_is_uncertain)

    def test_future_time_is_clamped_to_now(self):
        payload = self.departure(occurred_at=(timezone.now() + timedelta(hours=3)).isoformat())
        response = self.send(payload)
        movement = Movement.objects.get(pk=response.json()["movement"])
        self.assertLessEqual(movement.departure_at, timezone.now())

    def test_invalid_record_is_kept_and_admins_are_notified_once(self):
        payload = self.departure(fields={"vehicle": str(self.vehicle.pk), "driver_choice": str(self.driver.pk), "departure_km": "900"})
        csrf = self.csrf()
        response = self.send(payload, csrf)
        self.assertEqual(response.status_code, 422)
        self.assertIn("no puede ser menor", " ".join(response.json()["errors"]))
        submission = OfflineSubmission.objects.get(client_id=payload["id"])
        self.assertEqual(submission.status, OfflineSubmission.STATUS_ERROR)
        self.assertEqual(submission.payload["fields"]["departure_km"], "900")
        notifications = Notification.objects.filter(title="Registro de Portería con problema").count()
        self.assertGreater(notifications, 0)
        self.send(payload, csrf)
        self.assertEqual(Notification.objects.filter(title="Registro de Portería con problema").count(), notifications)
        # Corregido en el equipo y reenviado con el mismo código: se registra.
        payload["fields"]["departure_km"] = "1001"
        self.assertEqual(self.send(payload, csrf).status_code, 200)
        self.assertEqual(OfflineSubmission.objects.get(client_id=payload["id"]).status, OfflineSubmission.STATUS_OK)

    def test_second_device_departure_for_same_vehicle_is_a_problem(self):
        csrf = self.csrf()
        self.send(self.departure(), csrf)
        response = self.send(self.departure(fields={"vehicle": str(self.vehicle.pk), "driver_custom": "Otro", "departure_km": "1010"}), csrf)
        self.assertEqual(response.status_code, 422)
        self.assertIn("viaje abierto", " ".join(response.json()["errors"]))

    def test_entry_already_closed_elsewhere_is_a_problem(self):
        now = timezone.now()
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_km=1000, return_km=1010,
                                           departure_at=now - timedelta(hours=1), return_at=now)
        entry = {"id": str(uuid.uuid4()), "kind": "entry", "movement_pk": movement.pk,
                 "occurred_at": now.isoformat(), "fields": {"return_km": "1020"}}
        response = self.send(entry)
        self.assertEqual(response.status_code, 422)
        self.assertIn("otro equipo", response.json()["errors"][0])

    def test_discard_marks_problem_as_discarded(self):
        payload = self.departure(fields={"vehicle": str(self.vehicle.pk), "departure_km": "1010"})
        csrf = self.csrf()
        self.send(payload, csrf)
        self.send({"id": payload["id"], "kind": "departure", "action": "discard"}, csrf)
        self.assertEqual(OfflineSubmission.objects.get(client_id=payload["id"]).status, OfflineSubmission.STATUS_DISCARDED)

    def test_user_without_departure_permission_cannot_send_departures(self):
        self.user.permissions = ["returns.view", "returns.close"]
        self.user.save(update_fields=["permissions"])
        self.client.post("/ingresar/", {"user_id": self.user.pk, "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value})
        snapshot = self.client.get(SNAPSHOT).json()
        self.assertFalse(snapshot["user"]["can_depart"])
        self.assertTrue(snapshot["user"]["can_return"])
        response = self.send(self.departure(), snapshot["csrf"])
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Movement.objects.filter(vehicle=self.vehicle).exists())

    def test_toll_worksite_requires_load(self):
        site = WorkSite.objects.create(name="Obra Peaje")
        site.toll_vehicles.add(self.vehicle)
        payload = self.departure(fields={"vehicle": str(self.vehicle.pk), "driver_choice": str(self.driver.pk),
                                         "worksite_choice": str(site.pk), "departure_km": "1010"})
        self.assertEqual(self.send(payload).status_code, 422)
        payload["fields"]["toll_load"] = "Arena"
        response = self.send(payload)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Movement.objects.get(pk=response.json()["movement"]).is_toll)

    def test_online_form_with_same_code_is_not_saved_twice(self):
        code = str(uuid.uuid4())
        data = {"vehicle": self.vehicle.pk, "driver_choice": self.driver.pk, "departure_km": "1010", "offline_id": code}
        token = self.csrf()
        self.client.post("/salidas/nueva/", {**data, "csrfmiddlewaretoken": token})
        self.client.post("/salidas/nueva/", {**data, "csrfmiddlewaretoken": token})
        self.assertEqual(Movement.objects.filter(vehicle=self.vehicle).count(), 1)
        # El mismo formulario reenviado desde el equipo tampoco se duplica.
        response = self.send({"id": code, "kind": "departure", "offline": True, "occurred_at": timezone.now().isoformat(),
                              "fields": {"vehicle": str(self.vehicle.pk), "driver_choice": str(self.driver.pk), "departure_km": "1010"}})
        self.assertEqual(response.json()["status"], "duplicate")

    def test_shell_and_service_worker_have_no_personal_data(self):
        Movement.objects.create(vehicle=self.vehicle, driver_name="Chofer Secreto", departure_km=1000, departure_at=timezone.now())
        shell = Client().get("/sin-conexion/")
        self.assertEqual(shell.status_code, 200)
        self.assertNotContains(shell, "Chofer Secreto")
        self.assertContains(shell, "offline-porteria.js")
        worker = Client().get("/sw.js")
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(worker["Service-Worker-Allowed"], "/")
        self.assertIn("text/javascript", worker["Content-Type"])
        self.assertContains(worker, "/sin-conexion/")

    def test_forms_carry_offline_code_field(self):
        self.assertContains(self.client.get("/salidas/nueva/"), 'data-offline-kind="departure"')
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_km=1000, departure_at=timezone.now())
        self.assertContains(self.client.get(f"/entradas/{movement.pk}/cerrar/"), 'data-offline-kind="entry"')

    def test_history_marks_movements_loaded_offline(self):
        response = self.send(self.departure())
        Movement.objects.filter(pk=response.json()["movement"]).update(return_at=timezone.now(), return_km=1020)
        self.assertContains(self.client.get("/historial-completo/"), "offline-loaded-tag")

    def test_service_worker_leaves_file_uploads_to_the_browser(self):
        # Safari pierde el cuerpo (y el código CSRF) de los formularios con fotos que pasan por el worker.
        worker = Client().get("/sw.js").content.decode()
        self.assertIn('request.method !== "GET" && !PORTERIA.test(url.pathname)) return;', worker)

    def test_photo_inputs_open_the_crop_editor(self):
        self.assertContains(self.client.get("/mi-usuario/foto/"), "data-photo-crop")
        self.assertContains(self.client.get("/"), "flota/photo-crop.js")

    def test_trash_toggle_animation_script_on_both_screens(self):
        # El botón "Con basura" se anima en la salida normal y en Portería sin conexión.
        self.assertContains(self.client.get("/salidas/nueva/"), "flota/toggles.js")
        self.assertContains(Client().get("/sin-conexion/"), "flota/toggles.js")
