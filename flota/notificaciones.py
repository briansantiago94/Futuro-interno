"""Pantalla y API de las notificaciones al teléfono, y la revisión periódica que llama Supabase."""
import json
import logging
import os

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import push
from .access import current_app_user, require_app_user
from .models import PushDevice

log = logging.getLogger(__name__)

MAX_BODY = 4096


def read_json(request):
    if len(request.body) > MAX_BODY:
        raise ValueError
    data = json.loads(request.body or b"{}")
    if not isinstance(data, dict):
        raise ValueError
    return data


def clean_endpoint(value):
    if not isinstance(value, str) or not value.startswith("https://") or len(value) > 700:
        raise ValueError
    return value


def device_payload(device, user):
    return {
        "subscribed": True,
        "kinds": [kind for kind in device.kinds if push.can_receive(user, kind)],
        "overdue_hours": device.overdue_hours,
    }


def bad_request():
    return JsonResponse({"error": "Datos inválidos."}, status=400)


@require_GET
@require_app_user
def push_settings(request):
    user = current_app_user(request)
    devices = list(user.push_devices.all())
    return render(request, "flota/push_settings.html", {
        "kinds": push.available_kinds(user),
        "overdue_choices": PushDevice.OVERDUE_CHOICES,
        "public_key": push.public_key() if push.enabled() else "",
        "devices": devices,
    })


@require_POST
@require_app_user
def push_device_state(request):
    user = current_app_user(request)
    try:
        endpoint = clean_endpoint(read_json(request).get("endpoint"))
    except ValueError:
        return bad_request()
    device = PushDevice.objects.filter(endpoint=endpoint, user=user).first()
    if not device:
        return JsonResponse({"subscribed": False})
    return JsonResponse(device_payload(device, user))


@require_POST
@require_app_user
def push_device_save(request):
    """Alta o cambio de un equipo. Si el navegador lo usaba otra persona, pasa a quien ingresó ahora."""
    user = current_app_user(request)
    try:
        data = read_json(request)
        endpoint = clean_endpoint(data.get("endpoint"))
        keys = data.get("keys") or {}
        p256dh, auth = keys.get("p256dh"), keys.get("auth")
        if not isinstance(p256dh, str) or not isinstance(auth, str) or len(push.unb64u(p256dh)) != 65 \
                or not 16 <= len(push.unb64u(auth)) <= 32:
            raise ValueError
        allowed = {kind for kind, _, _ in push.available_kinds(user)}
        kinds = [kind for kind in data.get("kinds") or [] if kind in allowed]
        hours = int(data.get("overdue_hours") or 8)
        if hours not in dict(PushDevice.OVERDUE_CHOICES):
            raise ValueError
        label = str(data.get("label") or "")[:120]
    except (ValueError, TypeError, AttributeError, json.JSONDecodeError):
        return bad_request()
    with transaction.atomic():
        device, created = PushDevice.objects.select_for_update().get_or_create(
            endpoint=endpoint,
            defaults={"user": user, "p256dh": p256dh, "auth": auth, "label": label, "kinds": kinds, "overdue_hours": hours},
        )
        if not created:
            if device.user_id != user.pk:
                device.state = {}
            device.user, device.p256dh, device.auth = user, p256dh, auth
            device.kinds, device.overdue_hours, device.failures = kinds, hours, 0
            device.label = label or device.label
            device.save()
    return JsonResponse(device_payload(device, user))


@require_POST
@require_app_user
def push_device_delete(request):
    user = current_app_user(request)
    try:
        data = read_json(request)
        if data.get("id"):
            deleted, _ = PushDevice.objects.filter(pk=int(data["id"]), user=user).delete()
        else:
            deleted, _ = PushDevice.objects.filter(endpoint=clean_endpoint(data.get("endpoint")), user=user).delete()
    except (ValueError, TypeError, json.JSONDecodeError):
        return bad_request()
    return JsonResponse({"deleted": bool(deleted)})


@require_POST
@require_app_user
def push_device_test(request):
    user = current_app_user(request)
    try:
        endpoint = clean_endpoint(read_json(request).get("endpoint"))
    except (ValueError, json.JSONDecodeError):
        return bad_request()
    device = PushDevice.objects.filter(endpoint=endpoint, user=user).first()
    if not device:
        return JsonResponse({"sent": False, "error": "Este equipo no tiene las notificaciones activadas."}, status=404)
    sent = push.deliver([device], PushDevice.KIND_ADMIN, push.message(
        "Notificaciones activadas", "Desde ahora vas a recibir acá los avisos de salidas, vueltas y fichadas.", "/mi-usuario/notificaciones/telefono/", "prueba"))
    return JsonResponse({"sent": bool(sent)})


@csrf_exempt
@require_POST
def push_cron(request):
    """Revisión cada 5 minutos (pg_cron de Supabase). Protegida con su propia clave, sin sesión."""
    if not cron_authorized(request.headers.get("Authorization", "")):
        return JsonResponse({"error": "No autorizado"}, status=401)
    return JsonResponse(push.run_checks())


def cron_authorized(supplied):
    token = os.environ.get("NOTIFY_CRON_TOKEN", "")
    if token:
        return len(token) >= 32 and constant_time_compare(supplied, "Bearer " + token)
    supplied = supplied[7:] if supplied.startswith("Bearer ") else ""
    if not getattr(settings, "CLOUD_MODE", False) or connection.vendor != "postgresql" or not 32 <= len(supplied) <= 200:
        return False
    # La clave la genera y guarda Supabase (vault); la base sólo responde si coincide.
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT public.flota_notify_token_ok(%s::text)", [supplied])
            return cursor.fetchone()[0] is True
    except DatabaseError:
        log.warning("No se pudo validar la clave de la revisión periódica")
        return False
