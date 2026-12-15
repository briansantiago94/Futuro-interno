"""Notificaciones al teléfono y al navegador (Web Push, RFC 8030/8291/8292).

Cada equipo se suscribe desde "Notificaciones" y elige qué avisos recibir. El aviso viaja
cifrado: el servicio de notificaciones del teléfono (Google, Apple, Mozilla) no puede leerlo.

Claves en variables de entorno:
    VAPID_PUBLIC_KEY   punto público P-256 sin comprimir, base64url (65 bytes)
    VAPID_PRIVATE_KEY  escalar privado P-256, base64url (32 bytes). Nunca se muestra.
En la nube, sin estas variables, las claves se derivan de DJANGO_SECRET_KEY.
Sin claves no se envía nada y la página explica que no están configuradas.
"""
import base64
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import lru_cache
from urllib.parse import urlsplit

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from .models import AttendancePunch, FichadorSync, Movement, PushDevice
from .permissions import allowed

log = logging.getLogger(__name__)

ADMIN, MOVEMENTS, OVERDUE, PUNCHES, FICHADOR = (
    PushDevice.KIND_ADMIN, PushDevice.KIND_MOVEMENTS, PushDevice.KIND_OVERDUE,
    PushDevice.KIND_PUNCHES, PushDevice.KIND_FICHADOR,
)
KIND_HELP = {
    ADMIN: "Viajes editados o borrados y registros de Portería con problema.",
    MOVEMENTS: "Cada vez que se registra una salida o una entrada en Portería.",
    OVERDUE: "Un vehículo lleva afuera más horas de las que elijas, y un resumen a las 20 de los que siguen afuera.",
    PUNCHES: "Cada fichada del reloj MB360, con nombre y hora.",
    FICHADOR: "La PC del reloj dejó de comunicarse, no puede leer el reloj o mandó fichadas atrasadas.",
}
# Cuánto espera el servicio de notificaciones si el teléfono está apagado: un aviso viejo ya no sirve.
TTL = {ADMIN: 24 * 3600, MOVEMENTS: 3600, OVERDUE: 6 * 3600, PUNCHES: 1800, FICHADOR: 12 * 3600}
END_OF_DAY_HOUR = 20
HEARTBEAT_SILENCE = timedelta(minutes=15)
LATE_PUNCH = timedelta(minutes=30)


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@lru_cache(maxsize=2)
def _derived(secret):
    """Claves VAPID estables derivadas de la clave secreta de Django: nada extra que configurar ni copiar."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    order = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
    seed = HKDF(hashes.SHA256(), 48, b"futuro-web-push", b"vapid-v1").derive(secret.encode())
    scalar = int.from_bytes(seed, "big") % (order - 1) + 1
    point = ec.derive_private_key(scalar, ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64u(scalar.to_bytes(32, "big")), b64u(point)


def _keys():
    private, public = os.environ.get("VAPID_PRIVATE_KEY", "").strip(), os.environ.get("VAPID_PUBLIC_KEY", "").strip()
    if private or public:
        return private, public
    if getattr(settings, "CLOUD_MODE", False) and len(settings.SECRET_KEY or "") >= 32:
        return _derived(settings.SECRET_KEY)
    return "", ""


def public_key():
    private, public = _keys()
    return public if private else ""


def enabled():
    return all(_keys())


@lru_cache(maxsize=2)
def _private_key(raw):
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec.derive_private_key(int.from_bytes(unb64u(raw), "big"), ec.SECP256R1())


def subject():
    origin = getattr(settings, "APP_ORIGIN", "") or "https://futurogarita.vercel.app"
    return origin if origin.startswith("https://") else "https://futurogarita.vercel.app"


def vapid_authorization(endpoint):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": subject()}
    signing = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "." + \
        b64u(json.dumps(claims, separators=(",", ":")).encode())
    der = _private_key(_keys()[0]).sign(signing.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    token = signing + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={token}, k={public_key()}"


def encrypt(device, payload):
    import http_ece
    from cryptography.hazmat.primitives.asymmetric import ec
    return http_ece.encrypt(payload, private_key=ec.generate_private_key(ec.SECP256R1()),
                            dh=unb64u(device.p256dh), auth_secret=unb64u(device.auth), version="aes128gcm")


def post(device, body, ttl, urgency):
    """Entrega un aviso cifrado. Devuelve el código HTTP del servicio de notificaciones."""
    import requests
    response = requests.post(device.endpoint, data=body, timeout=(3, 6), headers={
        "Authorization": vapid_authorization(device.endpoint),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": urgency,
    })
    return response.status_code


def deliver(devices, kind, message):
    """Envía un aviso a varios equipos en paralelo. Nunca lanza errores."""
    devices = list(devices)
    if not devices or not enabled():
        return 0
    payload = json.dumps(message, ensure_ascii=False).encode()
    urgency = "high" if kind in (PUNCHES, MOVEMENTS, FICHADOR) else "normal"

    def one(device):
        try:
            return device, post(device, encrypt(device, payload), TTL.get(kind, 3600), urgency)
        except Exception as error:  # red caída, suscripción dañada: no frena a los demás
            log.warning("No se pudo enviar un aviso (%s)", type(error).__name__)
            return device, None

    with ThreadPoolExecutor(max_workers=min(8, len(devices))) as pool:
        results = list(pool.map(one, devices))
    ok = [device.pk for device, status in results if status and 200 <= status < 300]
    # 404/410: el usuario desactivó las notificaciones o desinstaló la app. La suscripción ya no existe.
    gone = [device.pk for device, status in results if status in (404, 410)]
    failed = [device.pk for device, status in results if device.pk not in ok and device.pk not in gone]
    PushDevice.objects.filter(pk__in=gone).delete()
    PushDevice.objects.filter(pk__in=ok).update(last_sent_at=timezone.now(), failures=0)
    if failed:
        PushDevice.objects.filter(pk__in=failed).update(failures=F("failures") + 1)
        PushDevice.objects.filter(pk__in=failed, failures__gte=60).delete()
    return len(ok)


def can_receive(user, kind):
    if not user or not user.active:
        return False
    if kind == ADMIN:
        return user.can_manage_all
    if kind in (MOVEMENTS, OVERDUE):
        results = [allowed(user, name) for name in ("index", "departure_create", "entry_list")]
        return any(result is None or result for result in results)
    result = allowed(user, "attendance_dashboard")
    if result is None:
        return user.can_manage_all
    return bool(result)


def available_kinds(user):
    return [(kind, label, KIND_HELP[kind]) for kind, label in PushDevice.KIND_CHOICES if can_receive(user, kind)]


def devices_for(kind, users=None):
    queryset = PushDevice.objects.select_related("user")
    if users is not None:
        queryset = queryset.filter(user__in=users)
    return [device for device in queryset if kind in (device.kinds or []) and can_receive(device.user, kind)]


def message(title, body, url="/", tag=""):
    return {"title": title[:120], "body": body[:300], "url": url, "tag": tag}


def notify(kind, title, body, url="/", tag="", users=None):
    """Programa un aviso para después de guardar los datos (si se revierte, no se avisa)."""
    if not enabled():
        return

    def run():
        try:
            deliver(devices_for(kind, users), kind, message(title, body, url, tag))
        except Exception:
            log.exception("Falló el envío de notificaciones")

    transaction.on_commit(run)


# ---------- Avisos de cada parte de la app ----------

def hhmm(value):
    return timezone.localtime(value).strftime("%H:%M")


def duration(delta):
    minutes = max(0, int(delta.total_seconds() // 60))
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return f"{hours} h {minutes} min"
    return f"{hours} h" if hours else f"{minutes} min"


def trip_extras(movement):
    """Remitos y peaje al final del aviso, después de la hora."""
    extras = []
    numbers = [number for number in movement.remittances.values_list("number", flat=True) if number]
    if numbers:
        extras.append(("Remito " if len(numbers) == 1 else "Remitos ") + ", ".join(numbers))
    if movement.is_toll:
        extras.append("\U0001F6A7")
    return extras


def movement_departed(movement):
    details = [movement.driver_name, movement.destination, f"salió {hhmm(movement.departure_at)}",
               *trip_extras(movement)]
    notify(MOVEMENTS, f"Salió {movement.vehicle.display_name}", " · ".join(part for part in details if part),
           reverse("index"), f"viaje-{movement.pk}")


def movement_returned(movement):
    away = duration(movement.return_at - movement.departure_at)
    details = [movement.driver_name, f"volvió {hhmm(movement.return_at)}", f"estuvo afuera {away}",
               *trip_extras(movement)]
    notify(MOVEMENTS, f"Volvió {movement.vehicle.display_name}", " · ".join(part for part in details if part),
           reverse("index"), f"viaje-{movement.pk}")


def admin_notice(title, body, url=""):
    notify(ADMIN, title, body, url or reverse("notifications"), "")


def punches_received(punches):
    """Fichadas recién llegadas del reloj. Las viejas (historial, reenvíos) no se avisan."""
    recent = [punch for punch in punches if punch.punched_at >= timezone.now() - timedelta(hours=3)]
    if not recent:
        return
    url = reverse("attendance_dashboard")
    name = lambda punch: punch.staff_member.full_name if punch.staff_member_id else f"ID {punch.dni} (sin nombre)"
    if len(recent) <= 4:
        for punch in sorted(recent, key=lambda item: item.punched_at):
            notify(PUNCHES, punch_title(punch), f"{name(punch)} · {hhmm(punch.punched_at)}", url, f"fichada-{punch.pk}")
        return
    names = ", ".join(name(punch) for punch in sorted(recent, key=lambda item: item.punched_at)[:6])
    notify(PUNCHES, f"{len(recent)} fichadas nuevas", names + ("…" if len(recent) > 6 else ""), url, "fichadas")


def punch_title(punch):
    if punch.punch_type == AttendancePunch.ENTRY:
        return "Fichó entrada"
    if punch.punch_type == AttendancePunch.EXIT:
        return "Fichó salida"
    return "Fichada para revisar"


def fichador_notice(title, body):
    notify(FICHADOR, title, body, reverse("attendance_dashboard"), "fichador")


# ---------- Revisiones periódicas (cada 5 minutos, desde Supabase) ----------

def overdue_check(now):
    open_movements = list(Movement.objects.open().select_related("vehicle").order_by("departure_at"))
    open_ids = {movement.pk for movement in open_movements}
    local_now = timezone.localtime(now)
    today = local_now.date().isoformat()
    sent = 0
    for device in devices_for(OVERDUE):
        state = dict(device.state or {})
        warned = set(state.get("afuera", [])) & open_ids
        limit = now - timedelta(hours=device.overdue_hours)
        late = [movement for movement in open_movements if movement.departure_at <= limit and movement.pk not in warned]
        if late:
            if len(late) == 1:
                movement = late[0]
                title = "Vehículo demorado"
                body = " · ".join(part for part in [
                    f"{movement.vehicle.display_name} lleva {duration(now - movement.departure_at)} afuera",
                    movement.driver_name, movement.destination] if part)
            else:
                title = "Vehículos demorados"
                body = (f"{len(late)} llevan más de {device.overdue_hours} h afuera: "
                        + ", ".join(movement.vehicle.display_name for movement in late[:6]))
            sent += deliver([device], OVERDUE, message(title, body, reverse("index"), "afuera"))
            warned |= {movement.pk for movement in late}
        if local_now.hour >= END_OF_DAY_HOUR and state.get("cierre") != today:
            state["cierre"] = today
            if open_movements:
                count = len(open_movements)
                title = ("Cierre del día: sigue 1 vehículo afuera" if count == 1
                         else f"Cierre del día: siguen {count} vehículos afuera")
                body = ", ".join(movement.vehicle.display_name for movement in open_movements[:8])
                sent += deliver([device], OVERDUE, message(title, body, reverse("index"), "cierre"))
        state["afuera"] = sorted(warned)
        if state != (device.state or {}):
            PushDevice.objects.filter(pk=device.pk).update(state=state)
    return sent


def fichador_check(now):
    """Avisa una sola vez si la PC del reloj deja de mandar su señal; el regreso se avisa al recibirla."""
    with transaction.atomic():
        sync = FichadorSync.objects.select_for_update().filter(pk=1).first()
        if not sync or not sync.last_heartbeat:
            return 0  # agente anterior sin señal periódica: no hay cómo saber si está apagado
        alerts = dict(sync.alerts or {})
        if now - sync.last_heartbeat < HEARTBEAT_SILENCE or alerts.get("silencio"):
            return 0
        alerts["silencio"] = now.isoformat()
        sync.alerts = alerts
        sync.save(update_fields=["alerts"])
        fichador_notice("El fichador no responde",
                        f"La PC del reloj no se comunica desde las {hhmm(sync.last_heartbeat)}. "
                        "Revisá que esté encendida y con internet.")
    return 1


def run_checks(now=None):
    now = now or timezone.now()
    return {"afuera": overdue_check(now), "fichador": fichador_check(now)}
