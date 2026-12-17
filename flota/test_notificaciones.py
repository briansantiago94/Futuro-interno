import base64
import json
import os
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.test import Client, TestCase, modify_settings, override_settings
from django.utils import timezone

from . import push, test_isolation  # noqa: F401
from .models import AppUser, AttendancePunch, FrequentDriver, FichadorSync, Movement, MovementRemittance, PushDevice, StaffMember, Vehicle

ZONE = timezone.get_fixed_timezone(-180)


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def vapid_env():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    private = key.private_numbers().private_value.to_bytes(32, "big")
    return {"VAPID_PUBLIC_KEY": b64u(public), "VAPID_PRIVATE_KEY": b64u(private)}, key


def browser_keys():
    """Claves como las que genera el navegador al suscribirse."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = os.urandom(16)
    return key, auth, {"p256dh": b64u(public), "auth": b64u(auth)}


class PushTestCase(TestCase):
    def setUp(self):
        push._private_key.cache_clear()
        env, self.server_key = vapid_env()
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sent = []
        self.keys = {}
        self.status = 201
        post = patch.object(push, "post", side_effect=self.fake_post)
        post.start()
        self.addCleanup(post.stop)
        self.admin = AppUser.objects.create(name="Admin Avisos", role=AppUser.ROLE_ADMIN, requires_password=False,
                                            web_access_enabled=True)
        self.operator = AppUser.objects.create(name="Garita Avisos", role=AppUser.ROLE_OPERATOR, requires_password=False,
                                               web_access_enabled=True)
        self.vehicle = Vehicle.objects.create(name="CAMION", identifier="AV100", tracks_mileage=False)

    def fake_post(self, device, body, ttl, urgency):
        self.sent.append({"device": device, "body": body, "ttl": ttl, "urgency": urgency})
        return self.status

    def device(self, user, kinds, **extra):
        key, auth, keys = browser_keys()
        device = PushDevice.objects.create(user=user, endpoint=f"https://push.example.com/{user.pk}/{len(kinds)}/{os.urandom(4).hex()}",
                                           p256dh=keys["p256dh"], auth=keys["auth"], kinds=kinds, **extra)
        self.keys[device.endpoint] = (key, auth)
        return device

    def decrypt(self, item):
        import http_ece
        key, auth = self.keys[item["device"].endpoint]
        raw = http_ece.decrypt(item["body"], private_key=key, auth_secret=auth, version="aes128gcm")
        return json.loads(raw)

    def titles(self):
        return [self.decrypt(item)["title"] for item in self.sent]


class PushDeliveryTests(PushTestCase):
    def test_message_is_encrypted_for_the_browser_and_signed_for_the_push_service(self):
        device = self.device(self.admin, [PushDevice.KIND_ADMIN])
        self.assertEqual(push.deliver([device], push.ADMIN, push.message("Hola", "Prueba de aviso", "/x/", "t")), 1)
        item = self.sent[0]
        self.assertNotIn(b"Prueba de aviso", item["body"])
        self.assertEqual(self.decrypt(item), {"title": "Hola", "body": "Prueba de aviso", "url": "/x/", "tag": "t"})
        # Firma VAPID verificable con la clave pública del servidor.
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        header = push.vapid_authorization(device.endpoint)
        token = header.split("t=")[1].split(",")[0]
        signing, signature = token.rsplit(".", 1)
        raw = push.unb64u(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        self.server_key.public_key().verify(der, signing.encode(), ec.ECDSA(hashes.SHA256()))
        claims = json.loads(push.unb64u(signing.split(".")[1]))
        self.assertEqual(claims["aud"], "https://push.example.com")
        self.assertTrue(claims["sub"].startswith("https://"))
        device.refresh_from_db()
        self.assertIsNotNone(device.last_sent_at)

    def test_unsubscribed_device_is_removed_and_failures_are_counted(self):
        gone = self.device(self.admin, [PushDevice.KIND_ADMIN])
        self.status = 410
        push.deliver([gone], push.ADMIN, push.message("a", "b"))
        self.assertFalse(PushDevice.objects.filter(pk=gone.pk).exists())
        broken = self.device(self.admin, [PushDevice.KIND_ADMIN])
        self.status = 500
        push.deliver([broken], push.ADMIN, push.message("a", "b"))
        broken.refresh_from_db()
        self.assertEqual(broken.failures, 1)

    def test_without_keys_nothing_is_sent(self):
        self.device(self.admin, [PushDevice.KIND_ADMIN])
        with patch.dict(os.environ, {"VAPID_PRIVATE_KEY": ""}):
            with self.captureOnCommitCallbacks(execute=True):
                push.admin_notice("Movimiento borrado", "texto")
        self.assertEqual(self.sent, [])

    def test_each_user_only_gets_what_they_are_allowed_to_see(self):
        self.assertTrue(push.can_receive(self.admin, push.ADMIN))
        self.assertFalse(push.can_receive(self.operator, push.ADMIN))
        self.assertTrue(push.can_receive(self.operator, push.MOVEMENTS))
        self.assertFalse(push.can_receive(self.operator, push.PUNCHES))
        self.operator.permissions = ["attendance.view"]
        self.operator.save()
        self.assertTrue(push.can_receive(self.operator, push.PUNCHES))
        self.assertFalse(push.can_receive(self.operator, push.MOVEMENTS))
        self.operator.active = False
        self.assertFalse(push.can_receive(self.operator, push.PUNCHES))

    def test_admin_notice_reaches_admin_devices_after_commit(self):
        self.device(self.admin, [PushDevice.KIND_ADMIN])
        self.device(self.operator, [PushDevice.KIND_ADMIN, PushDevice.KIND_MOVEMENTS])
        from .views import notify_admins
        with self.captureOnCommitCallbacks(execute=True):
            notify_admins(self.operator, "Movimiento borrado", "Garita marcó como borrado un viaje.")
        self.assertEqual(self.titles(), ["Movimiento borrado"])
        self.assertEqual(self.sent[0]["device"].user, self.admin)


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class MovementPushTests(PushTestCase):
    def test_departure_and_entry_from_porteria_are_announced(self):
        self.device(self.operator, [PushDevice.KIND_MOVEMENTS])
        self.device(self.admin, [PushDevice.KIND_ADMIN])
        from .forms import DepartureForm, EntryCloseForm
        driver = FrequentDriver.objects.create(name="Juan Pérez")
        form = DepartureForm(data={"vehicle": self.vehicle.pk, "driver_choice": driver.pk, "destination": "Obra Norte"})
        self.assertTrue(form.is_valid(), form.errors)
        with self.captureOnCommitCallbacks(execute=True):
            movement = form.save()
        entry = EntryCloseForm(movement, data={}, occurred_at=movement.departure_at + timedelta(hours=2, minutes=5))
        self.assertTrue(entry.is_valid(), entry.errors)
        with self.captureOnCommitCallbacks(execute=True):
            entry.save()
        messages = [self.decrypt(item) for item in self.sent]
        self.assertEqual([m["title"] for m in messages], ["Salió CAMION - AV100", "Volvió CAMION - AV100"])
        self.assertIn("Juan Pérez", messages[0]["body"])
        self.assertIn("estuvo afuera 2 h 5 min", messages[1]["body"])
        self.assertTrue(all(item["device"].user == self.operator for item in self.sent))
        self.assertNotIn("Remito", messages[0]["body"])
        self.assertNotIn("\U0001F6A7", messages[0]["body"])

    def test_remittance_and_toll_go_after_the_time(self):
        self.device(self.operator, [PushDevice.KIND_MOVEMENTS])
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", destination="Obra Sur",
                                           departure_at=timezone.now(), is_toll=True)
        MovementRemittance.objects.create(movement=movement, number="0001-555")
        with self.captureOnCommitCallbacks(execute=True):
            push.movement_departed(movement)
        body = self.decrypt(self.sent[0])["body"]
        self.assertTrue(body.endswith(" · Remito 0001-555 · \U0001F6A7"), body)
        self.assertLess(body.index("salió"), body.index("Remito"))

    def test_overdue_vehicle_is_announced_once_and_day_summary_once(self):
        device = self.device(self.operator, [PushDevice.KIND_OVERDUE], overdue_hours=8)
        morning = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0)
        old = Movement.objects.create(vehicle=self.vehicle, driver_name="Rudi", departure_at=morning - timedelta(hours=9))
        other = Vehicle.objects.create(name="UTILITARIO", identifier="AV200", tracks_mileage=False)
        Movement.objects.create(vehicle=other, driver_name="Ana", departure_at=morning - timedelta(hours=1))
        first = push.overdue_check(morning)
        self.assertEqual(first, 1, self.titles())
        self.assertEqual(push.overdue_check(morning), 0)
        self.assertEqual(self.titles()[0], "Vehículo demorado")
        self.assertIn("lleva", self.decrypt(self.sent[0])["body"])
        evening = morning.replace(hour=20, minute=10)
        # A las 20:10 el segundo también pasó las 8 h, y además sale el resumen del día.
        self.assertEqual(push.overdue_check(evening), 2)
        self.assertEqual(self.titles()[-2], "Vehículo demorado")
        self.assertIn("UTILITARIO", self.decrypt(self.sent[-2])["body"])
        self.assertEqual(self.titles()[-1], "Cierre del día: siguen 2 vehículos afuera")
        self.assertEqual(push.overdue_check(evening + timedelta(minutes=5)), 0)
        device.refresh_from_db()
        self.assertEqual(len(device.state["afuera"]), 2)
        self.assertIn(old.pk, device.state["afuera"])


@override_settings(ROOT_URLCONF="cloud.urls" if "cloud" in settings.INSTALLED_APPS else "flota.urls", APP_ORIGIN="https://testserver")
class FichadorPushTests(PushTestCase):
    def setUp(self):
        super().setUp()
        self.token = "x" * 48
        patcher = patch.dict(os.environ, {"FICHADOR_TOKEN": self.token, "NOTIFY_CRON_TOKEN": "c" * 40})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.machine = Client(enforce_csrf_checks=True)
        StaffMember.objects.create(dni="123", full_name="Juan Fichador")
        self.device(self.admin, [PushDevice.KIND_PUNCHES, PushDevice.KIND_FICHADOR])

    def post(self, payload, **headers):
        with self.captureOnCommitCallbacks(execute=True):
            return self.machine.post("/api/fichador/fichadas", json.dumps(payload), content_type="application/json",
                                     secure=True, HTTP_AUTHORIZATION="Bearer " + self.token, **headers)

    def stamp(self, when):
        return timezone.localtime(when, timezone.get_current_timezone()).strftime("%Y-%m-%dT%H:%M:%S")

    def test_new_punch_is_announced_with_name_and_type(self):
        when = timezone.now() - timedelta(minutes=2)
        response = self.post({"fichadas": [{"id": "123", "fecha_hora": self.stamp(when)}]})
        self.assertEqual(response.status_code, 200)
        message = self.decrypt(self.sent[0])
        punch = AttendancePunch.objects.get()
        self.assertEqual(message["title"], push.punch_title(punch))
        self.assertTrue(message["title"].startswith("Fich"))
        self.assertEqual(message["body"], f"Juan Fichador · {timezone.localtime(punch.punched_at).strftime('%H:%M')}")

    def test_history_is_not_announced(self):
        self.post({"fichadas": [{"id": "123", "fecha_hora": "2026-01-05T07:30:00"}]})
        self.assertEqual(self.sent, [])

    def test_late_punches_warn_that_the_pc_was_not_sending(self):
        when = timezone.now() - timedelta(minutes=50)
        self.post({"fichadas": [{"id": "123", "fecha_hora": self.stamp(when)}]})
        self.assertIn("Llegaron fichadas con atraso", self.titles())

    def test_heartbeat_silence_and_recovery(self):
        latido = {"HTTP_X_FICHADOR_LATIDO": "1"}
        self.assertEqual(self.post({"reloj_ok": True, "pendientes": 0}, **latido).json(), {"ok": True})
        self.assertEqual(self.post({"reloj_ok": True}, **latido).status_code, 400)
        sync = FichadorSync.objects.get()
        self.assertTrue(sync.clock_ok)
        later = sync.last_heartbeat + timedelta(minutes=16)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(push.fichador_check(later), 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(push.fichador_check(later + timedelta(minutes=5)), 0)
        self.post({"reloj_ok": False, "pendientes": 3}, **latido)
        self.post({"reloj_ok": False, "pendientes": 3}, **latido)
        self.post({"reloj_ok": True, "pendientes": 0}, **latido)
        self.assertEqual(self.titles(), ["El fichador no responde", "El fichador volvió a conectarse",
                                         "La PC no puede leer el reloj", "El reloj volvió a responder"])

    def test_heartbeat_requires_the_machine_token(self):
        response = self.machine.post("/api/fichador/fichadas", json.dumps({"reloj_ok": True, "pendientes": 0}),
                                     content_type="application/json", secure=True,
                                     HTTP_AUTHORIZATION="Bearer " + "y" * 48, HTTP_X_FICHADOR_LATIDO="1")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(FichadorSync.objects.filter(last_heartbeat__isnull=False).exists())

    def test_periodic_check_needs_its_own_token(self):
        url = "/api/notificaciones/revisar"
        self.assertEqual(self.machine.post(url, secure=True).status_code, 401)
        self.assertEqual(self.machine.post(url, secure=True, HTTP_AUTHORIZATION="Bearer " + "x" * 40).status_code, 401)
        response = self.machine.post(url, secure=True, HTTP_AUTHORIZATION="Bearer " + "c" * 40)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"afuera", "fichador"})


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class PushSettingsTests(PushTestCase):
    def login(self, user):
        client = Client(enforce_csrf_checks=True)
        client.get("/ingresar/")
        client.post("/ingresar/", {"user_id": user.pk, "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        page = client.get("/mi-usuario/notificaciones/telefono/")
        self.assertEqual(page.status_code, 200)
        return client, page

    def api(self, client, name, body):
        return client.post(f"/api/notificaciones/equipo/{name}", json.dumps(body), content_type="application/json",
                           HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def test_operator_subscribes_with_only_allowed_kinds(self):
        client, page = self.login(self.operator)
        html = page.content.decode()
        self.assertIn("Cada salida y entrada", html)
        self.assertNotIn("Fichadas en tiempo real", html)
        self.assertIn(os.environ["VAPID_PUBLIC_KEY"], html)
        key, auth, keys = browser_keys()
        endpoint = "https://fcm.googleapis.com/fcm/send/abc"
        self.keys[endpoint] = (key, auth)
        response = self.api(client, "guardar", {"endpoint": endpoint, "keys": keys, "label": "Android · Chrome",
                                                "kinds": ["movimientos", "fichadas", "admin", "afuera"], "overdue_hours": 4})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["kinds"], ["movimientos", "afuera"])
        device = PushDevice.objects.get()
        self.assertEqual((device.user, device.overdue_hours, device.label), (self.operator, 4, "Android · Chrome"))
        self.assertEqual(self.api(client, "estado", {"endpoint": endpoint}).json()["subscribed"], True)
        self.assertEqual(self.api(client, "probar", {"endpoint": endpoint}).json(), {"sent": True})
        self.assertEqual(self.decrypt(self.sent[0])["title"], "Notificaciones activadas")
        self.assertEqual(self.api(client, "guardar", {"endpoint": endpoint, "keys": {"p256dh": "x", "auth": "y"}}).status_code, 400)
        self.assertEqual(self.api(client, "quitar", {"endpoint": endpoint}).json(), {"deleted": True})
        self.assertFalse(PushDevice.objects.exists())

    def test_browser_shared_by_another_user_moves_to_who_logged_in(self):
        old = self.device(self.admin, [PushDevice.KIND_ADMIN])
        client, _ = self.login(self.operator)
        keys = {"p256dh": old.p256dh, "auth": old.auth}
        self.api(client, "guardar", {"endpoint": old.endpoint, "keys": keys, "kinds": ["movimientos"]})
        old.refresh_from_db()
        self.assertEqual((old.user, old.kinds), (self.operator, ["movimientos"]))
        # Y no puede borrar equipos de otra persona.
        other = self.device(self.admin, [PushDevice.KIND_ADMIN])
        self.assertEqual(self.api(client, "quitar", {"id": other.pk}).json(), {"deleted": False})

    def test_menu_links_to_notifications(self):
        client, _ = self.login(self.operator)
        self.assertIn("/mi-usuario/notificaciones/telefono/", client.get("/").content.decode())


@modify_settings(MIDDLEWARE={"remove": ["flota.middleware.DatabaseSafetyMiddleware"]})
class AttendanceLiveTests(PushTestCase):
    def test_today_shows_latest_punches_and_connection(self):
        StaffMember.objects.create(dni="777", full_name="Ana En Vivo")
        AttendancePunch.objects.create(dni="777", punched_at=timezone.now() - timedelta(minutes=3), punch_type="entry")
        FichadorSync.objects.create(pk=1, last_heartbeat=timezone.now() - timedelta(minutes=1))
        client = Client()
        client.get("/ingresar/")
        client.post("/ingresar/", {"user_id": self.admin.pk})
        html = client.get("/asistencia/").content.decode()
        self.assertIn("Últimas fichadas", html)
        self.assertIn("Ana En Vivo", html)
        self.assertIn("Fichador conectado", html)
        self.assertIn("attendance-live", html)
        FichadorSync.objects.filter(pk=1).update(last_heartbeat=timezone.now() - timedelta(hours=1))
        self.assertIn("Fichador sin señal desde", client.get("/asistencia/").content.decode())


class VercelDependenciesTests(TestCase):
    """Vercel instala desde pyproject.toml: toda dependencia de la web debe estar ahí."""

    def test_pyproject_incluye_requirements(self):
        import re
        import tomllib
        from pathlib import Path

        root = Path(settings.BASE_DIR)
        name = lambda spec: re.split(r"[\[<>=!~ ;]", spec.strip(), maxsplit=1)[0].lower().replace("_", "-")
        declared = {name(dep) for dep in tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"]}
        required = {name(line) for line in (root / "requirements.txt").read_text().splitlines()
                    if line.strip() and not line.lstrip().startswith("#")}
        self.assertFalse(required - declared, f"Faltan en pyproject.toml: {sorted(required - declared)}")


class AttendanceLiveVersionTests(PushTestCase):
    """La pantalla pregunta sólo si hay novedades: la respuesta cambia cuando cambia algo."""

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.get("/ingresar/")
        self.client.post("/ingresar/", {"user_id": self.admin.pk})

    def version(self):
        response = self.client.get("/asistencia/novedades/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        return response.json()["version"]

    def test_version_cambia_con_fichadas_y_estado_del_fichador(self):
        first = self.version()
        self.assertEqual(first, self.version())
        html = self.client.get("/asistencia/").content.decode()
        self.assertIn(f'data-live-version="{first}"', html)
        self.assertIn('data-live-version-url="/asistencia/novedades/"', html)
        AttendancePunch.objects.create(dni="777", punched_at=timezone.now(), punch_type="entry")
        second = self.version()
        self.assertNotEqual(first, second)
        FichadorSync.objects.create(pk=1, last_heartbeat=timezone.now())
        self.assertNotEqual(second, self.version())

    def test_sin_sesion_no_responde(self):
        response = Client().get("/asistencia/novedades/")
        self.assertNotEqual(response.status_code, 200)
