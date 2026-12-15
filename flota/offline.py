"""Portería sin conexión.

La garita puede seguir registrando salidas y entradas cuando se corta internet:
el navegador guarda cada registro en el equipo, con la hora real y un código
único, y lo envía acá cuando vuelve la conexión. El código evita duplicados si
un envío se repite y los registros con problema quedan guardados con sus datos.
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse, QueryDict
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .access import current_app_user, require_app_user
from .forms import MILEAGE_WARNING_DELTA, DepartureForm, EntryCloseForm
from .models import FrequentDriver, Movement, OfflineSubmission, Vehicle, WorkSite
from .permissions import allowed

MAX_BODY_BYTES = 64 * 1024
MAX_AGE = timedelta(days=30)
DEPARTURE_FIELDS = {
    "vehicle", "driver_choice", "driver_custom", "worksite_choice", "destination_custom",
    "departure_km", "remittances", "has_trash", "toll_load", "departure_time", "notes", "confirm_mileage",
}
ENTRY_FIELDS = {"return_km", "remittances", "notes", "has_trash", "departure_time", "confirm_mileage"}
# Archivos que la garita necesita para abrir Portería sin conexión.
SHELL_ASSETS = ("flota/styles.css", "flota/theme.js", "flota/offline-sync.js", "flota/offline-porteria.js",
                "flota/app-icon-tight.png", "flota/desktop-shell.js", "flota/brand-logo.png")


def can_register(user, view_name):
    return allowed(user, view_name, "POST") is not False


def asset_version():
    urls = []
    for name in SHELL_ASSETS:
        try:
            urls.append(staticfiles_storage.url(name))
        except ValueError:
            urls.append(name)
    return hashlib.sha256("|".join(urls).encode()).hexdigest()[:12]


@require_GET
def service_worker(request):
    """El service worker vive en la raíz para poder atender toda la web."""
    try:
        icon = staticfiles_storage.url("flota/app-icon-tight.png")
    except ValueError:
        icon = "/static/flota/app-icon-tight.png"
    script = render(request, "flota/sw.js", {"version": asset_version(), "shell_url": reverse("offline_shell"), "icon_url": icon},
                    content_type="text/javascript; charset=utf-8")
    script["Service-Worker-Allowed"] = "/"
    script["Cache-Control"] = "no-cache"
    return script


@require_GET
def offline_shell(request):
    """Pantalla de Portería sin conexión: no contiene datos, los toma del equipo."""
    return render(request, "flota/offline.html")


def vehicle_data(vehicle):
    return {
        "id": vehicle.pk,
        "label": vehicle.display_name,
        "name": vehicle.name,
        "kind": vehicle.kind,
        "active": vehicle.active,
        "tracks_mileage": vehicle.tracks_mileage,
        "estimated": vehicle.tracks_mileage and vehicle.uses_estimated_distance,
        "odometer": vehicle.uses_odometer,
        "current_km": vehicle.current_km,
    }


@require_app_user
@require_GET
def offline_snapshot(request):
    """Lo mínimo para trabajar sin conexión: catálogos, viajes afuera y último KM."""
    user = current_app_user(request)
    open_movements = list(
        Movement.objects.open().select_related("vehicle").prefetch_related("remittances").order_by("departure_at")
    )
    vehicles = {vehicle.pk: vehicle for vehicle in Vehicle.objects.filter(active=True).order_by("name", "identifier")}
    for movement in open_movements:
        vehicles.setdefault(movement.vehicle_id, movement.vehicle)
    toll_rules = {}
    for worksite in WorkSite.objects.prefetch_related("toll_vehicles"):
        for vehicle in worksite.toll_vehicles.all():
            toll_rules.setdefault(str(vehicle.pk), []).append(worksite.name)
    return JsonResponse({
        "version": 1,
        "generated_at": timezone.now().isoformat(),
        "server_time": int(timezone.now().timestamp() * 1000),
        "csrf": get_token(request),
        "user": {
            "name": user.display_name,
            "can_depart": can_register(user, "departure_create"),
            "can_return": can_register(user, "entry_close"),
        },
        "mileage_warning_delta": MILEAGE_WARNING_DELTA,
        "vehicles": [vehicle_data(vehicle) for vehicle in vehicles.values()],
        "drivers": [{"id": d.pk, "name": d.name} for d in FrequentDriver.objects.filter(active=True).order_by("name")],
        "worksites": [{"id": w.pk, "name": w.name} for w in WorkSite.objects.filter(active=True).order_by("name")],
        "toll_rules": toll_rules,
        "open": [
            {
                "pk": movement.pk,
                "vehicle_id": movement.vehicle_id,
                "driver_name": movement.driver_name,
                "destination": movement.destination,
                "departure_at": movement.departure_at.isoformat(),
                "departure_km": movement.departure_km,
                "remittances": [remittance.number for remittance in movement.remittances.all()],
                "has_trash": movement.has_trash,
                "notes": movement.notes,
            }
            for movement in open_movements
        ],
    })


def parse_client_id(value):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def parse_occurred_at(value):
    """Hora real del registro. Un reloj adelantado nunca deja un registro en el futuro."""
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if timezone.is_naive(moment):
        return None
    return min(moment, timezone.now())


def form_data(fields, allowed_names):
    data = QueryDict(mutable=True)
    if not isinstance(fields, dict):
        return data
    for name, value in fields.items():
        if name not in allowed_names:
            continue
        if isinstance(value, list):
            value = json.dumps([str(item) for item in value], ensure_ascii=False)
        elif isinstance(value, bool):
            value = "on" if value else ""
        elif value is None:
            value = ""
        data[name] = str(value)[:10000]
    return data


def form_errors(form):
    messages = []
    if getattr(form, "mileage_warning", None):
        messages.append(form.mileage_warning)
    for name, errors in form.errors.items():
        field = form.fields.get(name)
        label = str(field.label) if field and field.label else ""
        for error in errors:
            messages.append(f"{label}: {error}" if label else str(error))
    return messages or ["No se pudo guardar el registro."]


def describe(kind, payload, movement=None):
    vehicle = movement.vehicle.display_name if movement else ""
    if not vehicle:
        vehicle_id = (payload.get("fields") or {}).get("vehicle") if isinstance(payload.get("fields"), dict) else None
        found = Vehicle.objects.filter(pk=vehicle_id).first() if str(vehicle_id or "").isdigit() else None
        vehicle = found.display_name if found else (payload.get("label") or "un vehículo")
    return f"{'Salida' if kind == OfflineSubmission.KIND_DEPARTURE else 'Entrada'} de {str(vehicle)[:120]}"


def resolve_entry_movement(payload):
    movement_pk = payload.get("movement_pk")
    if movement_pk is not None:
        if not str(movement_pk).isdigit():
            return None, "El viaje indicado no es válido."
        movement = Movement.objects.select_related("vehicle").filter(pk=int(movement_pk), is_deleted=False).first()
        return movement, None if movement else "Ese viaje ya no existe o fue borrado."
    reference = parse_client_id(payload.get("departure_ref"))
    if not reference:
        return None, "Falta indicar a qué salida corresponde esta entrada."
    departure = OfflineSubmission.objects.filter(client_id=reference, kind=OfflineSubmission.KIND_DEPARTURE).first()
    if not departure or departure.status != OfflineSubmission.STATUS_OK or not departure.movement_id:
        return None, "La salida de este viaje todavía no se registró. Resolvé primero la salida."
    movement = Movement.objects.select_related("vehicle").filter(pk=departure.movement_id, is_deleted=False).first()
    return movement, None if movement else "La salida de este viaje fue borrada."


def record_error(client_id, kind, payload, errors, occurred_at, user, notify=True):
    existing = OfflineSubmission.objects.filter(client_id=client_id).first()
    first_time = existing is None or existing.status != OfflineSubmission.STATUS_ERROR
    OfflineSubmission.objects.update_or_create(
        client_id=client_id,
        defaults={
            "kind": kind, "status": OfflineSubmission.STATUS_ERROR, "movement": None,
            "was_offline": bool(payload.get("offline")), "occurred_at": occurred_at,
            "device": str(payload.get("device") or "")[:120], "user_name": str(payload.get("user_name") or user.display_name)[:80],
            "payload": payload, "errors": errors,
        },
    )
    if notify and first_time:
        from .views import notify_admins
        when = timezone.localtime(occurred_at).strftime("%d/%m %H:%M") if occurred_at else "hora desconocida"
        notify_admins(
            user,
            "Registro de Portería con problema",
            f"{describe(kind, payload)} cargada el {when} no se pudo guardar: {' '.join(errors)[:400]} "
            "Quedó pendiente en el equipo de la garita para corregirla.",
            reverse("offline_shell"),
        )


def process_submission(user, payload):
    """Guarda una salida o una entrada enviada por la garita. Devuelve (estado HTTP, respuesta)."""
    client_id = parse_client_id(payload.get("id"))
    kind = payload.get("kind")
    if not client_id or kind not in (OfflineSubmission.KIND_DEPARTURE, OfflineSubmission.KIND_ENTRY):
        return 400, {"status": "invalid", "errors": ["El registro no tiene un formato válido."]}

    existing = OfflineSubmission.objects.filter(client_id=client_id).first()
    if payload.get("action") == "discard":
        if existing and existing.status == OfflineSubmission.STATUS_ERROR:
            existing.status = OfflineSubmission.STATUS_DISCARDED
            existing.errors = [*existing.errors, f"Descartado por {user.display_name}."]
            existing.save(update_fields=["status", "errors", "updated_at"])
        return 200, {"status": "discarded"}
    if existing and existing.status == OfflineSubmission.STATUS_OK:
        return 200, {"status": "duplicate", "movement": existing.movement_id}
    if existing and existing.status == OfflineSubmission.STATUS_DISCARDED:
        return 200, {"status": "discarded"}

    view_name = "departure_create" if kind == OfflineSubmission.KIND_DEPARTURE else "entry_close"
    if not can_register(user, view_name):
        return 403, {"status": "forbidden", "errors": ["Tu usuario no tiene permiso para registrar esto."]}

    occurred_at = parse_occurred_at(payload.get("occurred_at"))
    if occurred_at is None:
        return 400, {"status": "invalid", "errors": ["Falta la hora del registro."]}
    if timezone.now() - occurred_at > MAX_AGE:
        errors = ["El registro tiene más de 30 días. Cargalo a mano desde el historial."]
        record_error(client_id, kind, payload, errors, occurred_at, user)
        return 422, {"status": "error", "errors": errors}

    movement = None
    if kind == OfflineSubmission.KIND_DEPARTURE:
        form = DepartureForm(form_data(payload.get("fields"), DEPARTURE_FIELDS), occurred_at=occurred_at)
    else:
        movement, problem = resolve_entry_movement(payload)
        if problem:
            record_error(client_id, kind, payload, [problem], occurred_at, user)
            return 422, {"status": "error", "errors": [problem]}
        if not movement.is_open:
            errors = ["Este viaje ya tiene la entrada registrada, quizás desde otro equipo."]
            record_error(client_id, kind, payload, errors, occurred_at, user)
            return 422, {"status": "error", "errors": errors}
        form = EntryCloseForm(movement, form_data(payload.get("fields"), ENTRY_FIELDS), occurred_at=occurred_at)

    if not form.is_valid():
        errors = form_errors(form)
        record_error(client_id, kind, payload, errors, occurred_at, user)
        return 422, {"status": "error", "errors": errors}
    try:
        with transaction.atomic():
            saved = form.save()
            if payload.get("offline"):
                saved.loaded_offline = True
                saved.save(update_fields=["loaded_offline", "updated_at"])
            OfflineSubmission.objects.update_or_create(
                client_id=client_id,
                defaults={
                    "kind": kind, "status": OfflineSubmission.STATUS_OK, "movement": saved,
                    "was_offline": bool(payload.get("offline")), "occurred_at": occurred_at,
                    "device": str(payload.get("device") or "")[:120],
                    "user_name": str(payload.get("user_name") or user.display_name)[:80],
                    "payload": payload, "errors": [],
                },
            )
    except IntegrityError:
        errors = ["Otro equipo registró este movimiento al mismo tiempo. Revisá Portería."]
        record_error(client_id, kind, payload, errors, occurred_at, user)
        return 422, {"status": "error", "errors": errors}
    return 200, {"status": "ok", "movement": saved.pk, "label": describe(kind, payload, saved)}


@require_app_user
@require_POST
def offline_submit(request):
    if len(request.body) > MAX_BODY_BYTES:
        return JsonResponse({"status": "invalid", "errors": ["El registro es demasiado grande."]}, status=400)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"status": "invalid", "errors": ["El registro no tiene un formato válido."]}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"status": "invalid", "errors": ["El registro no tiene un formato válido."]}, status=400)
    status, body = process_submission(current_app_user(request), payload)
    return JsonResponse(body, status=status)


def submitted_offline_id(request):
    """Código único que la página agrega a los formularios de salida y entrada."""
    return parse_client_id(request.POST.get("offline_id"))


def already_registered(request):
    client_id = submitted_offline_id(request)
    if not client_id:
        return None
    return OfflineSubmission.objects.filter(client_id=client_id, status=OfflineSubmission.STATUS_OK).first()


def record_online_submission(request, kind, movement):
    """Una salida o entrada guardada en línea también se anota con su código,
    para que un reintento del mismo formulario no la duplique."""
    client_id = submitted_offline_id(request)
    if not client_id:
        return
    user = current_app_user(request)
    OfflineSubmission.objects.update_or_create(
        client_id=client_id,
        defaults={"kind": kind, "status": OfflineSubmission.STATUS_OK, "movement": movement,
                  "was_offline": False, "occurred_at": timezone.now(),
                  "user_name": user.display_name[:80] if user else "", "payload": {}, "errors": []},
    )
