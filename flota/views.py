import hashlib
import re
import zipfile
import tempfile
from calendar import monthrange
from pathlib import Path
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.core import signing
from django.template.loader import render_to_string
from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.formats import date_format
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.text import Truncator, slugify
from django.views.decorators.http import require_POST

from .access import current_app_user, login_app_user, logout_app_user, require_app_user, require_full_access
from .attendance_schedule import evaluate_attendance
from .attendance_import import (
    attach_staff_member_to_attendance,
    delete_punch,
    import_attendance_punches,
    import_staff_list,
    rebuild_attendance_days_for_dni,
    remove_attendance_dni,
    remove_attendance_import,
)
from .excel_import import (
    candidate_summary,
    ignored_vehicle_summary,
    import_manual_candidates,
    import_safe_candidates,
    parse_all_archives,
)
from .forms import (
    AccessEntryEditForm,
    AccessEntryForm,
    AttendanceDatUploadForm,
    AttendanceImportForm,
    ConcreteDeliveryEditForm,
    ConcreteDeliveryForm,
    SupplierForm,
    SupplierDeliveryForm,
    SupplierDeliveryEditForm,
    AppUserCreateForm,
    AppUserEditForm,
    DepartureForm,
    EntryCloseForm,
    FrequentDriverForm,
    MovementEditForm,
    MovementTollForm,
    PasswordChangeForm,
    is_legacy_weekend_guard_group_name,
    recalculate_vehicle_current_km,
    StaffGroupForm,
    StaffListUploadForm,
    StaffMemberForm,
    SpreadsheetArchiveForm,
    SpreadsheetUploadForm,
    UserPhotoForm,
    VehicleForm,
    VehicleKmAdjustmentForm,
    WorkSiteForm,
)
from .models import (
    AccessEntry,
    AppUser,
    AttendanceDay,
    AttendanceImport,
    AttendancePunch,
    ConcreteDelivery,
    Supplier,
    SupplierDelivery,
    FrequentDriver,
    LoginAttempt,
    Movement,
    Notification,
    SpreadsheetArchive,
    StaffGroup,
    StaffMember,
    Vehicle,
    VehicleKmAdjustment,
    WorkSite,
    worksite_match_key,
)
from .reports import (
    MONTHS,
    access_report,
    attendance_days_in_period,
    available_years,
    destination_report,
    expanded_years,
    month_name,
    month_period,
    monthly_breakdown,
    movements_started_in_period,
    optional_month_period,
    parse_int,
    parse_month_year,
    parse_year,
    parse_year_value,
    period_from_request,
    period_report,
    safe_parse_date,
    vehicle_stats,
    year_period,
)


# reportlab y PIL se cargan recién al exportar: Portería y las listas arrancan más rápido en frío.
def export_format(value):
    from .pdf_exports import export_format as selected
    return selected(value)


def export_table(*args, **kwargs):
    from .pdf_exports import export_table as build
    return build(*args, **kwargs)


def export_table_pdf(*args, **kwargs):
    from .pdf_exports import export_table_pdf as build
    return build(*args, **kwargs)


def export_vehicle_usage(*args, **kwargs):
    from .pdf_exports import export_vehicle_usage as build
    return build(*args, **kwargs)


def export_vehicle_usage_pdf(*args, **kwargs):
    from .pdf_exports import export_vehicle_usage_pdf as build
    return build(*args, **kwargs)
from .spreadsheet_preview import build_spreadsheet_preview
from .permissions import allowed


def review_candidate_sort_key(candidate):
    has_complete_times = bool(candidate["departure_at"] and candidate["return_at"])
    reason_order = {
        "Coincidencia dudosa": 0,
        "KM de entrada menor al KM de salida": 1,
        "Falta hora de salida o entrada": 2,
    }
    return (
        0 if has_complete_times else 1,
        reason_order.get(candidate["reason"], 9),
        candidate["archive_id"],
        candidate["day"],
        candidate["row_number"],
    )


PAGE_SIZE = 100
PHONE_PAGE_SIZE = 25


def paginate(request, object_list, per_page=None):
    """Página pedida con ?pagina=N; un número inválido muestra la primera o la última.

    En teléfonos cada fila se ve como tarjeta, así que la página es más corta."""
    if per_page is None:
        per_page = PHONE_PAGE_SIZE if "Mobi" in request.headers.get("User-Agent", "") else PAGE_SIZE
    return Paginator(object_list, per_page).get_page(request.GET.get("pagina"))


def sorted_review_candidates(candidates):
    return sorted(
        (candidate for candidate in candidates if candidate["status"] == "review"),
        key=review_candidate_sort_key,
    )


def import_manual_selection(request, candidates):
    selected = {
        key.removeprefix("vehicle_"): value
        for key, value in request.POST.items()
        if key.startswith("vehicle_") and value
    }
    result = import_manual_candidates(candidates, selected)
    messages.success(
        request,
        f"Importados {result['created']} movimientos revisados. Omitidos {result['skipped']} duplicados.",
    )
    return redirect("index")


def safe_next_url(request, default_name="history"):
    """Solo rutas locales: también rechaza variantes como «/\\host» que el navegador lee como otro sitio."""
    url = request.POST.get("next") or request.GET.get("next")
    if url and url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts=None):
        return url
    return reverse(default_name)


def movement_notification_snapshot(movement):
    def iso(value):
        return value.isoformat() if value else ""

    return {
        "movement_id": movement.pk,
        "vehicle": movement.vehicle.display_name,
        "driver_name": movement.driver_name,
        "destination": movement.destination,
        "departure_at": iso(movement.departure_at),
        "return_at": iso(movement.return_at),
        "departure_km": movement.departure_km,
        "return_km": movement.return_km,
        "distance_km": movement.distance_km,
        "remittances": [remittance.number for remittance in movement.remittances.all()],
        "notes": movement.notes,
        "delete_reason": movement.delete_reason,
        "created_at": iso(movement.created_at),
        "deleted_at": iso(movement.deleted_at),
        "deleted_by_name": movement.deleted_by_name,
        "last_edited_at": iso(movement.last_edited_at),
        "last_edited_by_name": movement.last_edited_by_name,
    }


def notification_movement_details(notification):
    details = dict(notification.movement_snapshot or {})
    if notification.movement_id and not details:
        details = movement_notification_snapshot(notification.movement)
    for field in ("departure_at", "return_at", "created_at", "deleted_at", "last_edited_at"):
        value = details.get(field)
        details[field] = parse_datetime(value) if isinstance(value, str) and value else value
    return details


def notify_admins(actor, title, message, url="", movement=None):
    actor_name = actor.display_name if actor else ""
    snapshot = movement_notification_snapshot(movement) if movement else {}
    notifications = [
        Notification(
            recipient=admin,
            actor_name=actor_name,
            title=title,
            message=message,
            url=url,
            movement=movement,
            movement_snapshot=snapshot,
        )
        for admin in AppUser.objects.filter(role=AppUser.ROLE_ADMIN, active=True)
    ]
    Notification.objects.bulk_create(notifications)
    from . import push
    push.admin_notice(title, message, url)


def history_period_filter(queryset, start, end):
    return queryset.filter(departure_at__lt=end).filter(
        Q(return_at__gte=start)
        | Q(return_at__isnull=True, is_deleted=False)
        | Q(return_at__isnull=True, is_deleted=True, departure_at__gte=start)
    )


def movement_activity_item(movement):
    event_at = movement.deleted_at or movement.return_at or movement.departure_at
    return {
        "kind": "movement",
        "pk": movement.pk,
        "event_at": event_at,
        "type_label": "Vehículo empresa",
        "vehicle_label": movement.vehicle.display_name,
        "vehicle_kind": movement.vehicle.kind,
        "has_trash": movement.has_trash,
        "is_toll": movement.is_toll,
        "loaded_offline": movement.loaded_offline,
        "driver_name": movement.driver_name,
        "destination": movement.destination,
        "status_label": movement.status_label,
        "is_deleted": movement.is_deleted,
        "is_open": movement.is_open,
        "time_is_uncertain": movement.time_is_uncertain,
        "departure_at": movement.departure_at,
        "return_at": movement.return_at,
        "departure_km": movement.departure_km,
        "return_km": movement.return_km,
        "distance_km": movement.distance_km,
        "distance_is_estimated": movement.distance_is_estimated,
        "tracks_mileage": movement.vehicle.tracks_mileage,
        "remittances": list(movement.remittances.all()),
        "notes": movement.notes,
        "deleted_at": movement.deleted_at,
        "deleted_by_name": movement.deleted_by_name,
        "delete_reason": movement.delete_reason,
        "last_edited_at": movement.last_edited_at,
        "last_edited_by_name": movement.last_edited_by_name,
    }


def access_activity_item(entry):
    return {
        "kind": "access",
        "pk": entry.pk,
        "event_at": entry.exited_at or entry.entered_at,
        "type_label": "Acceso externo",
        "vehicle_label": entry.vehicle_text,
        "driver_name": entry.driver_name,
        "destination": "",
        "status_label": "Abierto" if entry.is_open else "Finalizado",
        "is_deleted": False,
        "is_open": entry.is_open,
        "time_is_uncertain": False,
        "departure_at": entry.entered_at,
        "return_at": entry.exited_at,
        "departure_km": None,
        "return_km": None,
        "distance_km": None,
        "distance_is_estimated": False,
        "tracks_mileage": False,
        "remittances": [],
        "notes": entry.notes,
        "created_by_name": entry.created_by_name,
    }


def combined_activity(limit=None, movements=None, access_entries=None):
    """Movimientos y accesos del más reciente al más antiguo; con límite, se corta en SQL."""
    movements = (
        (movements if movements is not None else Movement.objects.all())
        .select_related("vehicle")
        .prefetch_related("remittances")
        .annotate(event_at=Coalesce("deleted_at", "return_at", "departure_at"))
        .order_by("-event_at", "-updated_at", "-departure_at")
    )
    access_entries = (
        (access_entries if access_entries is not None else AccessEntry.objects.all())
        .annotate(event_at=Coalesce("exited_at", "entered_at"))
        .order_by("-event_at", "-entered_at")
    )
    if limit:
        movements = movements[:limit]
        access_entries = access_entries[:limit]
    items = [movement_activity_item(movement) for movement in movements]
    items += [access_activity_item(entry) for entry in access_entries]
    items.sort(key=lambda item: item["event_at"], reverse=True)
    return items[:limit] if limit else items


class ActivityFeed:
    """Bounded keyset queries over both event sources, with a stable cross-table tie-breaker."""
    PAGE_SIZE = 50
    SALT = "flota.full_history.cursor"

    def __init__(self, movements, access_entries, cursor=""):
        self.sources = (
            (movements.annotate(event_at=Coalesce("deleted_at", "return_at", "departure_at")).select_related("vehicle").prefetch_related("remittances"), "movement", movement_activity_item),
            (access_entries.annotate(event_at=Coalesce("exited_at", "entered_at")), "access", access_activity_item),
        )
        self.cursor = None
        if cursor:
            try:
                timestamp, pk, kind = signing.loads(cursor, salt=self.SALT)
                timestamp = parse_datetime(timestamp)
                if timestamp is None or timezone.is_naive(timestamp) or type(pk) is not int or pk < 1 or kind not in ("movement", "access"):
                    raise ValueError
                self.cursor = timestamp, pk, kind
            except (signing.BadSignature, ValueError, TypeError, OverflowError):
                raise ValueError("Cursor inválido.")

    def page(self):
        items = []
        for queryset, kind, convert in self.sources:
            if self.cursor:
                timestamp, pk, cursor_kind = self.cursor
                boundary = Q(event_at__lt=timestamp) | Q(event_at=timestamp, pk__lt=pk)
                # The two tables may share a timestamp and primary key.
                if kind < cursor_kind:
                    boundary |= Q(event_at=timestamp, pk=pk)
                queryset = queryset.filter(boundary)
            items.extend(convert(row) for row in queryset.order_by("-event_at", "-pk")[:self.PAGE_SIZE + 1])
        items.sort(key=lambda item: (item["event_at"], item["pk"], item["kind"]), reverse=True)
        has_more = len(items) > self.PAGE_SIZE
        items = items[:self.PAGE_SIZE]
        cursor = ""
        if has_more:
            last = items[-1]
            cursor = signing.dumps((last["event_at"].isoformat(), last["pk"], last["kind"]), salt=self.SALT)
        return items, has_more, cursor


def login_is_limited(user, remote_addr):
    since = timezone.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    # Por cuenta: en el escritorio la dirección remota es siempre la misma.
    failed_attempts = LoginAttempt.objects.filter(
        user=user,
        success=False,
        created_at__gte=since,
    ).count()
    return failed_attempts >= settings.LOGIN_FAILURE_LIMIT


def record_login_attempt(user, remote_addr, success):
    LoginAttempt.objects.create(
        user=user,
        user_name=user.name,
        remote_addr=remote_addr,
        success=success,
    )


def login_view(request):
    users = AppUser.objects.filter(active=True).order_by("id")
    if current_app_user(request):
        return redirect("index")

    if request.method == "POST":
        user = get_object_or_404(AppUser, pk=parse_int(request.POST.get("user_id")), active=True)
        password = request.POST.get("password", "")
        remote_addr = request.META.get("REMOTE_ADDR", "")
        if login_is_limited(user, remote_addr):
            messages.error(request, "Demasiados intentos incorrectos. Esperá unos minutos e intentá de nuevo.")
            return render(request, "flota/login.html", {"users": users}, status=429)
        if user.requires_password and not user.check_password(password):
            record_login_attempt(user, remote_addr, False)
            messages.error(request, "La contraseña no es correcta. Revisala e intentá nuevamente.")
            return render(request, "flota/login.html", {"users": users}, status=401)
        else:
            record_login_attempt(user, remote_addr, True)
            login_app_user(request, user)
            return redirect("index")

    return render(request, "flota/login.html", {"users": users})


@require_app_user
def logout_view(request):
    logout_app_user(request)
    return redirect("login")


def initial_password_change(request):
    """Primer ingreso con la contraseña inicial pública: obliga a definir una propia."""
    user = current_app_user(request)
    if not user:
        return redirect("login")
    if not (user.must_change_password and user.requires_password):
        return redirect("index")
    form = PasswordChangeForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        # La huella de sesión cambió con la contraseña: se renueva para no cerrar la sesión.
        login_app_user(request, user)
        messages.success(request, "Contraseña actualizada.")
        return redirect("index")
    return render(request, "flota/password_change.html", {"form": form, "initial_password": True})


@require_full_access
def password_change(request):
    user = current_app_user(request)
    form = PasswordChangeForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login_app_user(request, user)
        messages.success(request, "Contraseña actualizada.")
        return redirect("index")
    return render(request, "flota/password_change.html", {"form": form})


@require_full_access
def user_list(request):
    users = AppUser.objects.all().order_by("id")
    return render(request, "flota/user_list.html", {"users": users})


@require_full_access
def user_create(request):
    form = AppUserCreateForm(request.POST or None, request.FILES or None, current_user=current_app_user(request))
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"Usuario {user.name} creado.")
        if getattr(settings, 'CLOUD_MODE', False):
            from cloud.security import audit_user_change
            audit_user_change(request, user)
        return redirect("user_list")
    return render(request, "flota/user_form.html", {"form": form, "title": "Nuevo usuario"})


@require_full_access
def user_edit(request, pk):
    edited_user = get_object_or_404(AppUser, pk=pk)
    current_user = current_app_user(request)
    form = AppUserEditForm(
        current_user,
        request.POST or None,
        request.FILES or None,
        instance=edited_user,
    )
    if request.method == "POST" and form.is_valid():
        user = form.save()
        if user.pk == current_user.pk:
            # Editarse a sí mismo cambia la huella de sesión: se renueva para seguir dentro.
            login_app_user(request, user)
        messages.success(request, f"Usuario {user.name} actualizado.")
        if getattr(settings, 'CLOUD_MODE', False):
            from cloud.security import audit_user_change
            audit_user_change(request, user)
        return redirect("user_list")
    context = {"form": form, "title": f"Editar {edited_user.name}", "edited_user": edited_user}
    if getattr(settings, 'CLOUD_MODE', False):
        from cloud.devices import can_be_trusted, current_device, device_choices
        context["trusted_devices_allowed"] = can_be_trusted(edited_user)
        context["device_choices"] = device_choices(edited_user)
        context["this_device"] = current_device(request)
    return render(request, "flota/user_form.html", context)


@require_full_access
def user_toggle_password_required(request, pk):
    user = get_object_or_404(AppUser, pk=pk)
    if getattr(settings, 'CLOUD_MODE', False) and user.is_owner:
        return HttpResponseBadRequest('El propietario debe conservar una contraseña de acceso.')
    if request.method == "POST":
        if user.requires_password:
            user.requires_password = False
            user.save(update_fields=["requires_password"])
            messages.success(request, f"{user.name} ahora puede ingresar sin contraseña.")
        elif user.password_hash:
            user.requires_password = True
            user.save(update_fields=["requires_password"])
            messages.success(request, f"{user.name} ahora debe ingresar con contraseña.")
        else:
            messages.error(request, f"Primero cargá una contraseña para {user.name}.")
        if user.pk == current_app_user(request).pk:
            login_app_user(request, user)
        if getattr(settings, 'CLOUD_MODE', False):
            from cloud.security import audit_user_change
            audit_user_change(request, user)
    return redirect("user_list")


@require_full_access
def user_photo_change(request):
    user = current_app_user(request)
    form = UserPhotoForm(request.POST or None, request.FILES or None, instance=user)
    if request.method == "POST" and form.is_valid():
        form.save()
        request.app_user = user
        messages.success(request, "Foto actualizada.")
        return redirect("index")
    return render(request, "flota/user_photo_form.html", {"form": form})


LONG_OUTSIDE = timedelta(hours=3)
RECENT_ACTIVITY_LIMIT = 8


def can_run_view(user, name, method="POST"):
    """Misma regla que require_full_access, para decidir qué botones mostrar."""
    permitted = allowed(user, name, method)
    return permitted is True or (permitted is None and user.can_manage_all)


def day_label(moment, today):
    day = timezone.localtime(moment).date()
    if day == today:
        return "Hoy"
    if day == today - timedelta(days=1):
        return "Ayer"
    return date_format(day, "l j \\d\\e F").capitalize()


@require_app_user
def index(request):
    user = current_app_user(request)
    now = timezone.now()
    today = timezone.localdate()
    open_movements = list(
        Movement.objects.open()
        .select_related("vehicle")
        .prefetch_related("remittances")
        .order_by("departure_at")
    )
    for movement in open_movements:
        movement.is_long_outside = now - movement.departure_at >= LONG_OUTSIDE
    open_accesses = list(AccessEntry.objects.filter(exited_at__isnull=True).order_by("entered_at"))
    for entry in open_accesses:
        entry.is_long_outside = now - entry.entered_at >= LONG_OUTSIDE
    # Lo que sigue abierto ya está arriba; acá van los movimientos cerrados, agrupados por día.
    recent_activity = [item for item in combined_activity(limit=RECENT_ACTIVITY_LIMIT * 2) if not item["is_open"]]
    recent_activity = recent_activity[:RECENT_ACTIVITY_LIMIT]
    for item in recent_activity:
        item["day_label"] = day_label(item["event_at"], today)
    return render(
        request,
        "flota/index.html",
        {
            "open_movements": open_movements,
            "open_accesses": open_accesses,
            "recent_activity": recent_activity,
            "can_close_access": can_run_view(user, "access_close"),
        },
    )


@require_full_access
def vehicle_list(request):
    vehicles = Vehicle.objects.all().order_by("name")
    open_vehicle_ids = set(
        Movement.objects.open().values_list("vehicle_id", flat=True)
    )
    return render(
        request,
        "flota/vehicle_list.html",
        {"vehicles": vehicles, "open_vehicle_ids": open_vehicle_ids},
    )


@require_full_access
def vehicle_create(request):
    form = VehicleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        vehicle = form.save()
        messages.success(request, f"Vehículo {vehicle.display_name} creado.")
        return redirect("vehicle_list")
    return render(request, "flota/vehicle_form.html", {"form": form, "title": "Nuevo vehículo"})


@require_full_access
def vehicle_edit(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    form = VehicleForm(request.POST or None, instance=vehicle)
    if request.method == "POST" and form.is_valid():
        vehicle = form.save()
        messages.success(request, f"Ficha de {vehicle.display_name} actualizada.")
        return redirect("vehicle_list")
    return render(request, "flota/vehicle_form.html", {"form": form, "title": "Editar vehículo"})


@require_full_access
def vehicle_adjust_km(request, pk):
    """Corrige el KM (u horas) actual sin registrar una salida ni una entrada."""
    vehicle = get_object_or_404(Vehicle, pk=pk)
    form = VehicleKmAdjustmentForm(request.POST or None, vehicle=vehicle, initial={"km": vehicle.current_km})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            vehicle = Vehicle.objects.select_for_update().get(pk=vehicle.pk)
            VehicleKmAdjustment.objects.create(
                vehicle=vehicle, km=form.cleaned_data["km"], previous_km=vehicle.current_km,
                user_name=getattr(current_app_user(request), "display_name", "") or "",
                note=form.cleaned_data["note"].strip(),
            )
            recalculate_vehicle_current_km(vehicle)
        messages.success(request, f"KM de {vehicle.display_name} actualizado a {vehicle.current_km:,}.".replace(",", "."))
        return redirect("vehicle_list")
    return render(request, "flota/vehicle_km_form.html", {
        "form": form, "vehicle": vehicle, "adjustments": vehicle.km_adjustments.all()[:5],
    })


@require_full_access
def vehicle_cycle_mileage_mode(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    if request.method == "POST":
        if vehicle.tracks_mileage and not vehicle.uses_estimated_distance:
            vehicle.uses_estimated_distance = True
            mode = "Estimado"
        elif vehicle.tracks_mileage and vehicle.uses_estimated_distance:
            vehicle.tracks_mileage = False
            vehicle.uses_estimated_distance = False
            mode = "No"
        else:
            vehicle.tracks_mileage = True
            vehicle.uses_estimated_distance = False
            mode = "Si"
        vehicle.save(update_fields=["tracks_mileage", "uses_estimated_distance", "updated_at"])
        messages.success(request, f"Control KM de {vehicle.display_name}: {mode}.")
    return redirect("vehicle_list")


@require_full_access
def vehicle_delete(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    if request.method == "POST":
        name = vehicle.display_name
        try:
            vehicle.delete()
            messages.success(request, f"Vehículo {name} eliminado.")
        except ProtectedError:
            messages.error(request, f"No se puede eliminar {name} porque tiene movimientos asociados. Podés inactivarlo para que deje de estar disponible.")
    return redirect("vehicle_list")


@require_full_access
def vehicle_toggle_active(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    if request.method == "POST":
        vehicle.active = not vehicle.active
        vehicle.save(update_fields=["active", "updated_at"])
        state = "activado" if vehicle.active else "inactivado"
        messages.success(request, f"{vehicle.display_name} quedó {state}. El historial se conserva.")
    return redirect("vehicle_list")


@require_full_access
def supplier_catalog(request):
    existing = {" ".join(name.split()).casefold() for name in Supplier.objects.values_list("name", flat=True)}
    suggestions = {}
    for raw_name in SupplierDelivery.objects.values_list("supplier_name", flat=True):
        name = " ".join(raw_name.split())
        key = name.casefold()
        if name and key not in existing:
            row = suggestions.setdefault(key, {"name": name, "count": 0})
            row["count"] += 1
    return render(request, "flota/supplier_catalog.html", {
        "suppliers": Supplier.objects.all(),
        "supplier_suggestions": sorted(suggestions.values(), key=lambda row: (-row["count"], row["name"].casefold()))[:5],
    })


def recurrent_worksite_suggestions(limit=5):
    existing = {worksite.name.strip().casefold() for worksite in WorkSite.objects.all()}
    ignored = {"sin destino", "sin obra", "-"}
    destinations = {}
    for raw_name in Movement.objects.active().exclude(destination="").values_list("destination", flat=True):
        seen = set()
        for line in raw_name.splitlines():
            name = " ".join(line.split())
            key = name.casefold()
            if not name or key in existing or key in ignored or key in seen:
                continue
            seen.add(key)
            suggestion = destinations.setdefault(key, {"name": name, "count": 0})
            suggestion["count"] += 1
    return sorted(destinations.values(), key=lambda row: (-row["count"], row["name"].casefold()))[:limit]


@require_full_access
def catalog_list(request):
    return render(
        request,
        "flota/catalog_list.html",
        {
            "drivers": FrequentDriver.objects.all().order_by("name"),
            "worksites": WorkSite.objects.prefetch_related("toll_vehicles").order_by("name"),
            "worksite_suggestions": recurrent_worksite_suggestions(),
        },
    )


@require_full_access
def driver_create(request):
    form = FrequentDriverForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        driver = form.save()
        messages.success(request, f"Chofer {driver.name} guardado.")
        return redirect("catalog_list")
    return render(request, "flota/catalog_form.html", {"form": form, "title": "Nuevo chofer"})


@require_full_access
def driver_edit(request, pk):
    driver = get_object_or_404(FrequentDriver, pk=pk)
    form = FrequentDriverForm(request.POST or None, instance=driver)
    if request.method == "POST" and form.is_valid():
        driver = form.save()
        messages.success(request, f"Chofer {driver.name} actualizado.")
        return redirect("catalog_list")
    return render(request, "flota/catalog_form.html", {"form": form, "title": "Editar chofer"})


def _build_toll_rules():
    rules = {}
    for worksite in WorkSite.objects.prefetch_related("toll_vehicles"):
        for vehicle in worksite.toll_vehicles.all():
            rules.setdefault(str(vehicle.pk), []).append(worksite.name)
    return rules


def _delete_catalog_item(request, model, pk, label, redirect_to, verb="eliminado"):
    item = get_object_or_404(model, pk=pk)
    if request.method == "POST":
        name = item.name
        item.delete()
        messages.success(request, f"{label} {name} {verb}.")
    return redirect(redirect_to)


def _toggle_catalog_item(request, model, pk, label, redirect_to, states=("activado", "inactivado")):
    item = get_object_or_404(model, pk=pk)
    if request.method == "POST":
        item.active = not item.active
        item.save(update_fields=["active"])
        messages.success(request, f"{label} {item.name} {states[0] if item.active else states[1]}.")
    return redirect(redirect_to)


@require_full_access
def driver_delete(request, pk):
    return _delete_catalog_item(request, FrequentDriver, pk, "Chofer", "catalog_list")


@require_full_access
def driver_toggle_active(request, pk):
    return _toggle_catalog_item(request, FrequentDriver, pk, "Chofer", "catalog_list")


@require_full_access
def worksite_create(request):
    suggested_name = request.POST.get("suggested_name", "").strip()
    if request.method == "POST" and suggested_name:
        form = WorkSiteForm({"name": suggested_name, "active": True})
        if form.is_valid():
            worksite = form.save()
            messages.success(request, f"Obra {worksite.name} agregada a las obras habituales.")
        else:
            messages.error(request, "No se pudo agregar la obra sugerida. Es posible que ya exista.")
        return redirect("catalog_list")
    form = WorkSiteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        worksite = form.save()
        messages.success(request, f"Obra {worksite.name} guardada.")
        return redirect("catalog_list")
    return render(request, "flota/catalog_form.html", {"form": form, "title": "Nueva obra"})


@require_full_access
def worksite_edit(request, pk):
    worksite = get_object_or_404(WorkSite, pk=pk)
    form = WorkSiteForm(request.POST or None, instance=worksite)
    if request.method == "POST" and form.is_valid():
        worksite = form.save()
        messages.success(request, f"Obra {worksite.name} actualizada.")
        return redirect("catalog_list")
    return render(request, "flota/catalog_form.html", {"form": form, "title": "Editar obra"})


@require_full_access
def worksite_delete(request, pk):
    return _delete_catalog_item(request, WorkSite, pk, "Obra", "catalog_list", verb="eliminada")


@require_full_access
def worksite_toggle_active(request, pk):
    return _toggle_catalog_item(request, WorkSite, pk, "Obra", "catalog_list", states=("activada", "inactivada"))


def delete_attendance_dni_from_request(request, redirect_to):
    result = remove_attendance_dni(request.POST.get("dni", ""))
    if not result["dni"]:
        messages.error(request, "No se pudo leer el ID a eliminar.")
        return redirect(redirect_to)

    if result["staff_deleted"] or result["punches_deleted"] or result["days_deleted"]:
        messages.success(
            request,
            (
                f"ID {result['dni']} eliminado: "
                f"{result['punches_deleted']} fichadas y {result['days_deleted']} días quitados."
            ),
        )
    else:
        messages.warning(request, f"No había registros para el ID {result['dni']}.")
    return redirect(redirect_to)


def attendance_live_version():
    """Huella barata de lo que muestra Asistencia hoy: cambia cuando entra, se borra o se corrige
    una fichada, o cuando cambia el estado del fichador. Son dos consultas chicas."""
    from .models import FichadorSync
    punches = AttendancePunch.objects.aggregate(last=Max("pk"), total=Count("pk"), fixed=Max("manual_at"))
    sync = FichadorSync.objects.filter(pk=1).values_list("last_success", "last_heartbeat", "clock_ok").first()
    heartbeat = sync[1] if sync else None
    online = bool(heartbeat and timezone.now() - heartbeat < timedelta(minutes=15))
    days = AttendanceDay.objects.filter(work_date=timezone.localdate()).aggregate(total=Count("pk"))
    raw = f"{timezone.localdate()}|{punches['last']}|{punches['total']}|{punches['fixed']}|{days['total']}|{sync}|{online}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


@require_full_access
def attendance_live(request):
    response = JsonResponse({"version": attendance_live_version()})
    response["Cache-Control"] = "no-store"
    return response


@require_full_access
def attendance_dashboard(request):
    from .models import FichadorSync
    today = timezone.localdate()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete_dni":
            return delete_attendance_dni_from_request(request, "attendance_dashboard")
        if action == "delete_import":
            attendance_import = get_object_or_404(AttendanceImport, pk=parse_int(request.POST.get("import_id")))
            name = attendance_import.original_name
            remove_attendance_import(attendance_import)
            messages.success(request, f"Carga {name} eliminada. El histórico de asistencia quedó guardado.")
            return redirect("attendance_dashboard")

    raw_date = request.GET.get("fecha", "").strip()
    selected_date = safe_parse_date(raw_date) if raw_date else today
    if selected_date is None:
        messages.warning(request, "La fecha seleccionada no es válida. Elegí una fecha del calendario.")
        return redirect("attendance_dashboard")

    selected_days = (
        AttendanceDay.objects.filter(work_date=selected_date, staff_member__isnull=False)
        .filter(Q(entry_at__isnull=False) | Q(exit_at__isnull=False))
        .select_related("staff_member", "staff_member__group")
        .order_by("staff_member__group__name", "staff_member__full_name")
    )
    roster_rows = [(day.staff_member, day) for day in selected_days]

    attendance_groups = []
    group_lookup = {}
    for member, day in roster_rows:
        group_key = member.group_id or 0
        if group_key not in group_lookup:
            group_data = {
                "name": member.group.name if member.group else "Sin grupo",
                "members": [],
            }
            group_lookup[group_key] = group_data
            attendance_groups.append(group_data)
        evaluation = evaluate_attendance(day, member) if day else None
        has_punch = bool(day and (day.entry_at or day.exit_at))
        is_late = bool(evaluation and any(warning['kind'] == 'late' for warning in evaluation['warnings']))
        group_lookup[group_key]["members"].append({
            "member": member, "day": day, "evaluation": evaluation,
            "badge_kind": "late" if has_punch and is_late else "present" if has_punch else "missing",
            "badge_label": "Tarde" if has_punch and is_late else "Presente" if has_punch else "Sin fichada",
        })

    # Resumen informativo: no genera ausencias ni modifica fichadas.
    active_members = list(StaffMember.objects.filter(active=True).select_related('group'))
    active_ids = {member.pk for member in active_members}
    daily_days = [day for member, day in roster_rows if member.pk in active_ids]
    present_ids = set()
    late_ids = set()
    active_lookup = {member.pk: member for member in active_members}
    for day in daily_days:
        if not day or not (day.entry_at or day.exit_at):
            continue
        present_ids.add(day.staff_member_id)
        evaluation = evaluate_attendance(day, active_lookup[day.staff_member_id])
        if any(warning['kind'] == 'late' for warning in evaluation['warnings']):
            late_ids.add(day.staff_member_id)
    daily_summary = {'total': len(active_ids), 'present': len(present_ids),
                     'late': len(late_ids), 'absent': len(active_ids - present_ids)}
    missing_members = [member for member in active_members if member.pk not in present_ids]

    unknown_dnis = list(
        AttendanceDay.objects.filter(staff_member__isnull=True)
        .values("dni")
        .annotate(days_count=Count("id"), last_day=Max("work_date"))
        .order_by("-last_day", "dni")[:8]
    )

    fichador_sync = FichadorSync.objects.filter(pk=1).first()
    heartbeat = fichador_sync.last_heartbeat if fichador_sync else None
    recent_punches = []
    if selected_date == today:
        recent_punches = list(
            AttendancePunch.objects.filter(punched_at__date=today).select_related("staff_member").order_by("-punched_at")[:8]
        )
    return render(
        request,
        "flota/attendance_dashboard.html",
        {
            "attendance_groups": attendance_groups,
            "fichador_sync": fichador_sync,
            "fichador_online": bool(heartbeat and timezone.now() - heartbeat < timedelta(minutes=15)),
            "recent_punches": recent_punches,
            "live_version": attendance_live_version() if selected_date == today else "",
            "review_count": AttendancePunch.objects.filter(needs_review=True).count(),
            "can_correct_punches": can_run_view(current_app_user(request), "attendance_punch_correct"),
            "daily_summary": daily_summary,
            "missing_members": missing_members,
            "today": today,
            "yesterday": today - timedelta(days=1),
            "previous_date": selected_date - timedelta(days=1),
            "next_date": selected_date + timedelta(days=1) if selected_date < today else None,
            "displayed_people_count": len(roster_rows),
            "selected_date": selected_date,
            "unknown_dnis": unknown_dnis,
        },
    )


@require_full_access
def attendance_upload(request):
    form = AttendanceDatUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        uploaded_file = form.cleaned_data["file"]
        raw_bytes = uploaded_file.read()
        file_hash = hashlib.sha256(raw_bytes).hexdigest()
        uploaded_file.seek(0)
        attendance_import = AttendanceImport.objects.create(
            original_name=uploaded_file.name,
            file=uploaded_file,
            file_size=uploaded_file.size,
            content_hash=file_hash,
            fallback_date=form.cleaned_data.get("fallback_date"),
            notes=form.cleaned_data.get("notes", ""),
            imported_by_name=current_app_user(request).display_name,
        )
        result = import_attendance_punches(
            attendance_import,
            raw_bytes,
            fallback_date=form.cleaned_data.get("fallback_date"),
        )
        messages.success(
            request,
            (
                f"Archivo cargado: {result['parsed']} fichadas leídas, "
                f"{result['imported']} nuevas, {result['duplicates']} ya existentes, "
                f"{result['skipped']} líneas ignoradas."
            ),
        )
        if result["unknown_people"]:
            messages.warning(
                request,
                f"Hay {result['unknown_people']} ID del fichador sin nombre. Poneles nombre desde Asistencia o Personal.",
            )
        return redirect("attendance_dashboard")
    return render(request, "flota/attendance_upload.html", {"form": form})


@require_full_access
def attendance_import_list(request):
    page_obj = paginate(request, AttendanceImport.objects.order_by("-uploaded_at"))
    return render(
        request,
        "flota/attendance_import_list.html",
        {"imports": page_obj.object_list, "page_obj": page_obj},
    )


@require_full_access
def attendance_import_detail(request, pk):
    attendance_import = get_object_or_404(AttendanceImport, pk=pk)
    punches = (
        AttendancePunch.objects.filter(source_import=attendance_import)
        .select_related("staff_member")
        .order_by("punched_at", "dni", "id")[:150]
    )
    return render(
        request,
        "flota/attendance_import_detail.html",
        {"attendance_import": attendance_import, "punches": punches},
    )


@require_full_access
def attendance_import_edit(request, pk):
    attendance_import = get_object_or_404(AttendanceImport, pk=pk)
    form = AttendanceImportForm(request.POST or None, instance=attendance_import)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Carga de asistencia actualizada.")
        return redirect("attendance_import_detail", pk=attendance_import.pk)
    return render(
        request,
        "flota/attendance_import_form.html",
        {"form": form, "attendance_import": attendance_import},
    )


@require_full_access
def attendance_import_delete(request, pk):
    attendance_import = get_object_or_404(AttendanceImport, pk=pk)
    if request.method == "POST":
        name = attendance_import.original_name
        remove_attendance_import(attendance_import)
        messages.success(request, f"Carga {name} eliminada. El histórico de asistencia quedó guardado.")
        return redirect("attendance_import_list")
    return render(
        request,
        "flota/attendance_import_confirm_delete.html",
        {"attendance_import": attendance_import},
    )


@require_full_access
@require_POST
def attendance_punch_correct(request, pk):
    """Corrección manual de una fichada: manda sobre el botón, el orden y el horario."""
    punch = get_object_or_404(AttendancePunch, pk=pk)
    choice = request.POST.get("manual_type", "")
    allowed_choices = {value for value, _ in AttendancePunch.MANUAL_TYPE_CHOICES} | {""}
    if choice not in allowed_choices:
        return HttpResponseBadRequest("Corrección no válida.")
    punch.manual_type = choice
    punch.manual_by_name = current_app_user(request).display_name if choice else ""
    punch.manual_at = timezone.now() if choice else None
    with transaction.atomic():
        punch.save(update_fields=["manual_type", "manual_by_name", "manual_at"])
        rebuild_attendance_days_for_dni(punch.dni)
    when = timezone.localtime(punch.punched_at).strftime("%d/%m %H:%M")
    if choice:
        label = dict(AttendancePunch.MANUAL_TYPE_CHOICES)[choice]
        messages.success(request, f"Fichada del {when} marcada como {label}. Se recalcularon los días.")
    else:
        messages.success(request, f"Fichada del {when} vuelve a clasificarse automáticamente.")
    return punch_redirect(request, punch)


def punch_redirect(request, punch):
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(next_url)
    if punch.staff_member_id:
        return redirect("staff_detail", punch.staff_member_id)
    return redirect("attendance_dashboard")


@require_full_access
@require_POST
def attendance_punch_delete(request, pk):
    """Borra una fichada. Su día se recalcula; no vuelve aunque la PC del reloj la reenvíe."""
    punch = get_object_or_404(AttendancePunch, pk=pk)
    when = timezone.localtime(punch.punched_at).strftime("%d/%m/%Y %H:%M")
    delete_punch(punch, current_app_user(request).display_name)
    messages.success(request, f"Fichada del {when} borrada. Se recalculó su día.")
    return punch_redirect(request, punch)


@require_full_access
def attendance_review(request):
    """Fichadas que el sistema no pudo decidir solo. Al corregirlas, borrarlas o ignorarlas salen de la lista."""
    pending = AttendancePunch.objects.filter(needs_review=True)
    raw_date = request.GET.get("fecha", "").strip()
    selected_date = safe_parse_date(raw_date) if raw_date else None
    if raw_date and selected_date is None:
        messages.warning(request, "La fecha elegida no es válida.")
        return redirect("attendance_review")
    # Días con fichadas para revisar (fecha local de la fichada, no de la corrección).
    by_day = defaultdict(int)
    for when in pending.values_list("punched_at", flat=True):
        by_day[timezone.localdate(when)] += 1
    days = sorted(by_day.items(), reverse=True)
    punches = pending.select_related("staff_member").order_by("-punched_at", "-pk")
    if selected_date:
        start = timezone.make_aware(datetime.combine(selected_date, time.min))
        punches = punches.filter(punched_at__gte=start, punched_at__lt=start + timedelta(days=1))
    page_obj = paginate(request, punches, per_page=100)
    return render(request, "flota/attendance_review.html", {
        "punches": page_obj.object_list, "page_obj": page_obj, "days": days,
        "total": sum(by_day.values()), "selected_date": selected_date,
        "can_correct_punches": can_run_view(current_app_user(request), "attendance_punch_correct"),
    })


@require_full_access
def staff_list(request):
    if request.method == "POST" and request.POST.get("action") == "delete_dni":
        return delete_attendance_dni_from_request(request, "staff_list")

    query = request.GET.get("q", "").strip()
    staff = StaffMember.objects.select_related("group").all().order_by("full_name")
    if query:
        digits = "".join(char for char in query if char.isdigit())
        staff = staff.filter(
            Q(full_name__icontains=query)
            | Q(dni__icontains=digits or query)
            | Q(document_number__icontains=digits or query)
            | Q(group__name__icontains=query)
        )
    unknown_dnis = (
        AttendanceDay.objects.filter(staff_member__isnull=True)
        .values("dni")
        .annotate(days_count=Count("id"), last_day=Max("work_date"))
        .order_by("-last_day", "dni")
    )
    return render(
        request,
        "flota/staff_list.html",
        {"staff": staff, "query": query, "unknown_dnis": unknown_dnis},
    )


@require_full_access
def staff_detail(request, pk):
    from .attendance_schedule import schedules
    member = get_object_or_404(StaffMember.objects.select_related("group"), pk=pk)
    raw_from = request.GET.get('date_from', '').strip()
    raw_to = request.GET.get('date_to', '').strip()
    date_from = safe_parse_date(raw_from) if raw_from else None
    date_to = safe_parse_date(raw_to) if raw_to else None
    range_error = ''
    if (raw_from and date_from is None) or (raw_to and date_to is None):
        range_error = 'Revisá las fechas: elegí un día válido en Desde y Hasta.'
    elif date_from and date_to and date_from > date_to:
        range_error = 'La fecha Desde no puede ser posterior a Hasta.'
    days = AttendanceDay.objects.filter(staff_member=member)
    if range_error:
        days = days.none()
    else:
        if date_from:
            days = days.filter(work_date__gte=date_from)
        if date_to:
            days = days.filter(work_date__lte=date_to)
    # Se suma todo el período, antes de paginar, con una sola lectura de jornadas.
    definitions = schedules()
    late_minutes = 0
    for day in days.only('work_date', 'entry_at', 'exit_at', 'staff_member_id').order_by().iterator():
        evaluation = evaluate_attendance(day, member, definitions=definitions)
        late_minutes += sum(warning['minutes'] for warning in evaluation['warnings'] if warning['kind'] == 'late')
    page_obj = paginate(request, days.select_related('latest_import').order_by('-work_date', '-updated_at'))
    punches = (
        AttendancePunch.objects.filter(staff_member=member)
        .select_related("source_import")
        .order_by("-punched_at")[:120]
    )
    preserved = request.GET.copy()
    for field in ('date_from', 'date_to', 'pagina'):
        preserved.pop(field, None)
    clear_query = preserved.urlencode()
    return render(request, "flota/staff_detail.html", {
        "member": member, "days": page_obj.object_list, "page_obj": page_obj, "punches": punches,
        "review_punches": AttendancePunch.objects.filter(staff_member=member, needs_review=True).count(),
        "can_correct_punches": can_run_view(current_app_user(request), "attendance_punch_correct"),
        'date_from': raw_from, 'date_to': raw_to, 'range_error': range_error,
        'late_minutes': late_minutes, 'late_hours': late_minutes // 60, 'late_remainder': late_minutes % 60,
        'full_history': not raw_from and not raw_to, 'clear_query': clear_query,
    })

@require_full_access
def staff_create(request):
    initial = {}
    dni = "".join(char for char in request.GET.get("dni", "") if char.isdigit())
    if dni:
        initial["dni"] = dni
    form = StaffMemberForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        attach_staff_member_to_attendance(member)
        messages.success(request, f"{member.full_name} guardado en Personal.")
        return redirect("staff_list")
    return render(request, "flota/staff_form.html", {"form": form, "title": "Nuevo personal"})


@require_full_access
def staff_edit(request, pk):
    member = get_object_or_404(StaffMember, pk=pk)
    form = StaffMemberForm(request.POST or None, instance=member)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        attach_staff_member_to_attendance(member)
        messages.success(request, f"{member.full_name} actualizado.")
        return redirect("staff_list")
    return render(request, "flota/staff_form.html", {"form": form, "title": f"Editar {member.full_name}"})


@require_full_access
def staff_group_list(request):
    groups = [
        group
        for group in StaffGroup.objects.annotate(members_count=Count("members")).order_by("name")
        if not is_legacy_weekend_guard_group_name(group.name)
    ]
    return render(request, "flota/staff_group_list.html", {"groups": groups})


@require_full_access
def staff_group_create(request):
    form = StaffGroupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        group = form.save()
        messages.success(request, f"Grupo {group.name} creado.")
        return redirect("staff_group_list")
    return render(request, "flota/staff_group_form.html", {"form": form, "title": "Nuevo grupo"})


@require_full_access
def staff_group_edit(request, pk):
    group = get_object_or_404(StaffGroup, pk=pk)
    form = StaffGroupForm(request.POST or None, instance=group)
    if request.method == "POST" and form.is_valid():
        group = form.save()
        messages.success(request, f"Grupo {group.name} actualizado.")
        return redirect("staff_group_list")
    return render(request, "flota/staff_group_form.html", {"form": form, "title": f"Editar {group.name}"})


@require_full_access
def staff_group_toggle_active(request, pk):
    group = get_object_or_404(StaffGroup, pk=pk)
    if request.method == "POST":
        group.active = not group.active
        group.save(update_fields=["active", "updated_at"])
        state = "activado" if group.active else "inactivado"
        messages.success(request, f"Grupo {group.name} {state}.")
    return redirect("staff_group_list")


@require_full_access
def staff_group_detail(request, pk):
    group = get_object_or_404(StaffGroup, pk=pk)
    members = group.members.order_by("full_name")
    page_obj = paginate(
        request,
        AttendanceDay.objects.filter(staff_member__group=group)
        .select_related("staff_member", "latest_import")
        .order_by("-work_date", "name_snapshot", "dni"),
    )
    return render(
        request,
        "flota/staff_group_detail.html",
        {"group": group, "members": members, "days": page_obj.object_list, "page_obj": page_obj},
    )


@require_full_access
def staff_toggle_active(request, pk):
    member = get_object_or_404(StaffMember, pk=pk)
    if request.method == "POST":
        member.active = not member.active
        member.save(update_fields=["active", "updated_at"])
        state = "activado" if member.active else "inactivado"
        messages.success(request, f"{member.full_name} {state}.")
    return redirect("staff_list")


@require_full_access
def staff_upload(request):
    form = StaffListUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        uploaded_file = form.cleaned_data["file"]
        result = import_staff_list(uploaded_file.read())
        messages.success(
            request,
            (
                f"Lista procesada: {result['created']} nuevos, "
                f"{result['updated']} actualizados, {result['skipped']} líneas ignoradas."
            ),
        )
        return redirect("staff_list")
    return render(request, "flota/staff_upload.html", {"form": form})


@require_full_access
def concrete_dashboard(request):
    month, year, start, end, period_label = optional_month_period(request)
    period_deliveries = ConcreteDelivery.objects.filter(entered_at__gte=start, entered_at__lt=end)
    totals = period_deliveries.aggregate(
        entries=Count("id"), cubic_meters=Sum("cubic_meters"), worksites=Count("destination", distinct=True)
    )
    years = expanded_years(ConcreteDelivery.objects.dates("entered_at", "year"))
    return render(
        request,
        "flota/concrete_dashboard.html",
        {
            "deliveries": ConcreteDelivery.objects.all()[:5],
            "month": month,
            "year": year,
            "years": years,
            "months": MONTHS,
            "period_label": period_label,
            "summary": {
                "entries": totals["entries"] or 0,
                "cubic_meters": totals["cubic_meters"] or 0,
                "worksites": totals["worksites"] or 0,
            },
            "export_query": urlencode({"month": month or "", "year": year}),
        },
    )


@require_full_access
def concrete_create(request):
    form = ConcreteDeliveryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        delivery = form.save()
        messages.success(request, f"Ingreso de hormigón registrado: remito {delivery.remittance_number}.")
        return redirect(safe_next_url(request, "concrete_dashboard"))
    return render(
        request,
        "flota/concrete_form.html",
        {
            "form": form,
            "title": "Nueva entrada",
            "submit_label": "Registrar entrada",
            "next_url": safe_next_url(request, "concrete_dashboard"),
        },
    )


@require_full_access
def concrete_edit(request, pk):
    delivery = get_object_or_404(ConcreteDelivery, pk=pk)
    form = ConcreteDeliveryEditForm(request.POST or None, instance=delivery)
    if request.method == "POST" and form.is_valid():
        delivery = form.save()
        messages.success(request, f"Ingreso de hormigón actualizado: remito {delivery.remittance_number}.")
        return redirect(safe_next_url(request, "concrete_history"))
    return render(
        request,
        "flota/concrete_form.html",
        {
            "form": form,
            "title": "Editar ingreso de hormigón",
            "submit_label": "Guardar cambios",
            "next_url": safe_next_url(request, "concrete_history"),
        },
    )


@require_full_access
@require_POST
def concrete_delete(request, pk):
    delivery = get_object_or_404(ConcreteDelivery, pk=pk)
    remittance_number = delivery.remittance_number
    delivery.delete()
    messages.success(request, f"Ingreso de hormigón eliminado: remito {remittance_number}.")
    return redirect(safe_next_url(request, "concrete_history"))


@require_full_access
@require_POST
def concrete_close(request, pk):
    delivery = get_object_or_404(ConcreteDelivery, pk=pk)
    if delivery.exited_at is None:
        delivery.exited_at = timezone.now()
        delivery.save(update_fields=["exited_at", "updated_at"])
        messages.success(request, f"Salida registrada para el remito {delivery.remittance_number}.")
    return redirect(safe_next_url(request, "concrete_dashboard"))


@require_full_access
def concrete_history(request):
    month, year, start, end, period_label = optional_month_period(request)
    deliveries = ConcreteDelivery.objects.filter(entered_at__gte=start, entered_at__lt=end)
    years = expanded_years(ConcreteDelivery.objects.dates("entered_at", "year"))
    totals = deliveries.aggregate(cubic_meters=Sum("cubic_meters"), without_exit=Count("id", filter=Q(exited_at__isnull=True)))
    return render(
        request,
        "flota/concrete_history.html",
        {
            "deliveries": deliveries, "month": month or "", "year": year, "years": years, "months": MONTHS,
            "period_label": period_label, "cubic_meters": totals["cubic_meters"] or 0, "without_exit": totals["without_exit"],
            "export_query": urlencode({"month": month or "", "year": year}),
        },
    )


@require_full_access
def concrete_pdf_export(request):
    _month, _year, start, end, period_label = optional_month_period(request)
    deliveries = ConcreteDelivery.objects.filter(entered_at__gte=start, entered_at__lt=end)
    rows = [
        [
            timezone.localtime(delivery.entered_at).strftime("%d/%m/%Y"),
            delivery.supplier_name or "-",
            delivery.remittance_number,
            f"{delivery.cubic_meters:g}",
            delivery.destination,
            timezone.localtime(delivery.entered_at).strftime("%H:%M"),
            timezone.localtime(delivery.exited_at).strftime("%H:%M") if delivery.exited_at else "-",
        ]
        for delivery in deliveries
    ]
    totals = deliveries.aggregate(cubic_meters=Sum("cubic_meters"), without_exit=Count("id", filter=Q(exited_at__isnull=True)))
    return export_table_response(
        request,
        "Histórico de hormigón",
        period_label,
        ["Fecha", "Hormigonera", "Remito", "M³", "Obra / destino", "Entrada", "Salida"],
        rows,
        export_filename("hormigon", period_label=period_label),
        widths=[65, 105, 75, 45, 150, 60, 60],
        meta=[
            ("Ingresos", len(rows)),
            ("Hormigón recibido", f'{totals["cubic_meters"] or 0:g} m³'),
            ("Sin salida", totals["without_exit"] or 0),
        ],
    )


@require_full_access
def supplier_dashboard(request):
    month, year, start, end, period_label = optional_month_period(request)
    period_deliveries = SupplierDelivery.objects.filter(entered_at__gte=start, entered_at__lt=end)
    totals = period_deliveries.aggregate(entries=Count("id"), suppliers=Count("supplier_name", distinct=True))
    years = expanded_years(SupplierDelivery.objects.dates("entered_at", "year"))
    return render(
        request,
        "flota/supplier_dashboard.html",
        {
            "deliveries": SupplierDelivery.objects.all()[:5],
            "month": month,
            "year": year,
            "years": years,
            "months": MONTHS,
            "period_label": period_label,
            "summary": {"entries": totals["entries"] or 0, "suppliers": totals["suppliers"] or 0},
            "export_query": urlencode({"month": month or "", "year": year}),
        },
    )


@require_full_access
def supplier_create(request):
    form = SupplierDeliveryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        delivery = form.save()
        messages.success(request, f"Ingreso de proveedor registrado: remito {delivery.remittance_number}.")
        return redirect(safe_next_url(request, "supplier_dashboard"))
    return render(
        request,
        "flota/supplier_form.html",
        {
            "form": form,
            "title": "Nueva entrada",
            "submit_label": "Registrar entrada",
            "next_url": safe_next_url(request, "supplier_dashboard"),
        },
    )


@require_full_access
def supplier_edit(request, pk):
    delivery = get_object_or_404(SupplierDelivery, pk=pk)
    form = SupplierDeliveryEditForm(request.POST or None, instance=delivery)
    if request.method == "POST" and form.is_valid():
        delivery = form.save()
        messages.success(request, f"Ingreso de proveedor actualizado: remito {delivery.remittance_number}.")
        return redirect(safe_next_url(request, "supplier_history"))
    return render(
        request,
        "flota/supplier_form.html",
        {
            "form": form,
            "title": "Editar ingreso de proveedor",
            "submit_label": "Guardar cambios",
            "next_url": safe_next_url(request, "supplier_history"),
        },
    )


@require_full_access
@require_POST
def supplier_delete(request, pk):
    delivery = get_object_or_404(SupplierDelivery, pk=pk)
    remittance_number = delivery.remittance_number
    delivery.delete()
    messages.success(request, f"Ingreso de proveedor eliminado: remito {remittance_number}.")
    return redirect(safe_next_url(request, "supplier_history"))


@require_full_access
@require_POST
def supplier_close(request, pk):
    delivery = get_object_or_404(SupplierDelivery, pk=pk)
    if delivery.exited_at is None:
        now = timezone.now()
        if now < delivery.entered_at:
            messages.error(request, "Corregí la hora de ingreso antes de registrar la salida: está en el futuro.")
            return redirect(safe_next_url(request, "supplier_dashboard"))
        delivery.exited_at = now
        delivery.save(update_fields=["exited_at", "updated_at"])
        messages.success(request, f"Salida registrada para el remito {delivery.remittance_number}.")
    return redirect(safe_next_url(request, "supplier_dashboard"))


@require_full_access
def supplier_history(request):
    month, year, start, end, period_label = optional_month_period(request)
    deliveries = SupplierDelivery.objects.filter(entered_at__gte=start, entered_at__lt=end)
    years = expanded_years(SupplierDelivery.objects.dates("entered_at", "year"))
    without_exit = deliveries.filter(exited_at__isnull=True).count()
    return render(
        request,
        "flota/supplier_history.html",
        {
            "deliveries": deliveries, "month": month or "", "year": year, "years": years, "months": MONTHS,
            "period_label": period_label, "without_exit": without_exit,
            "export_query": urlencode({"month": month or "", "year": year}),
        },
    )


@require_full_access
def supplier_pdf_export(request):
    _month, _year, start, end, period_label = optional_month_period(request)
    deliveries = SupplierDelivery.objects.filter(entered_at__gte=start, entered_at__lt=end)
    rows = [
        [
            timezone.localtime(delivery.entered_at).strftime("%d/%m/%Y"),
            delivery.supplier_name or "-",
            delivery.remittance_number,
            delivery.merchandise,
            timezone.localtime(delivery.entered_at).strftime("%H:%M"),
            timezone.localtime(delivery.exited_at).strftime("%H:%M") if delivery.exited_at else "-",
        ]
        for delivery in deliveries
    ]
    totals = deliveries.aggregate(entries=Count("id"), suppliers=Count("supplier_name", distinct=True), without_exit=Count("id", filter=Q(exited_at__isnull=True)))
    return export_table_response(
        request,
        "Histórico de proveedor",
        period_label,
        ["Fecha", "Proveedor", "Remito", "Mercadería", "Entrada", "Salida"],
        rows,
        export_filename("proveedores", period_label=period_label),
        widths=[65, 120, 80, 215, 60, 60],
        meta=[
            ("Ingresos", totals["entries"] or 0),
            ("Proveedores distintos", totals["suppliers"] or 0),
            ("Sin salida", totals["without_exit"] or 0),
        ],
    )


@require_app_user
def departure_create(request):
    from .offline import already_registered, record_online_submission
    if request.method == "POST" and already_registered(request):
        messages.info(request, "Esa salida ya estaba registrada.")
        return redirect("index")
    form = DepartureForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        movement = form.save()
        record_online_submission(request, "departure", movement)
        message = f"Salida registrada para {movement.vehicle.display_name}."
        if form.toll_worksite:
            message += f" Se marcó como peaje porque en la obra {form.toll_worksite.name} esa patente paga peaje."
        messages.success(request, message)
        return redirect("index")
    vehicle_km_data = {
        str(vehicle.pk): {
            "current_km": vehicle.current_km,
            "tracks_mileage": vehicle.tracks_mileage,
            "uses_estimated_distance": vehicle.uses_estimated_distance,
        }
        for vehicle in Vehicle.objects.filter(active=True)
    }
    # Obras en las que cada vehículo paga peaje, para avisar antes de guardar.
    toll_rules = _build_toll_rules()
    return render(
        request,
        "flota/departure_form.html",
        {"form": form, "vehicle_km_data": vehicle_km_data, "toll_rules": toll_rules},
    )


@require_app_user
def entry_list(request):
    user = current_app_user(request)
    can_create_access = user.permissions is None or 'accesses.create' in user.permissions
    can_view_access = user.permissions is None or 'accesses.view' in user.permissions
    access_form = AccessEntryForm(app_user=user) if can_create_access else None
    if request.method == "POST" and request.POST.get("action") == "access_entry":
        access_form = AccessEntryForm(request.POST, app_user=current_app_user(request))
        if access_form.is_valid():
            entry = access_form.save()
            messages.success(request, f"Entrada de acceso registrada para {Truncator(entry.vehicle_text).chars(60)}.")
            return redirect("entry_list")

    open_movements = (
        Movement.objects.open()
        .select_related("vehicle")
        .prefetch_related("remittances")
        .order_by("departure_at")
    )
    recent_access_entries = AccessEntry.objects.order_by("-entered_at")[:8] if can_view_access else []
    return render(
        request,
        "flota/entry_list.html",
        {
            "open_movements": open_movements,
            "access_form": access_form,
            "recent_access_entries": recent_access_entries,
            "can_view_access": can_view_access,
        },
    )


@require_app_user
def entry_close(request, pk):
    movement = get_object_or_404(
        Movement.objects.select_related("vehicle").prefetch_related("remittances"),
        pk=pk,
    )
    from .offline import already_registered, record_online_submission
    if request.method == "POST" and already_registered(request):
        messages.info(request, "Esa entrada ya estaba registrada.")
        return redirect("index")
    if not movement.is_open:
        messages.info(request, "Ese viaje ya está cerrado.")
        return redirect("history")

    form = EntryCloseForm(movement, request.POST or None)
    if request.method == "POST" and form.is_valid():
        movement = form.save()
        record_online_submission(request, "entry", movement)
        messages.success(
            request,
            f"Entrada registrada para {movement.vehicle.display_name}.",
        )
        return redirect("index")
    return render(request, "flota/entry_close_form.html", {"form": form, "movement": movement})


@require_app_user
def movement_edit(request, pk):
    movement = get_object_or_404(
        Movement.objects.select_related("vehicle").prefetch_related("remittances"),
        pk=pk,
    )
    if movement.is_deleted:
        messages.error(request, "Ese movimiento está marcado como borrado y no se puede editar.")
        return redirect(safe_next_url(request))
    form = MovementEditForm(movement, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = current_app_user(request)
        movement = form.save(edited_by_name=user.display_name)
        if not user.can_manage_all:
            notify_admins(
                user,
                "Movimiento editado",
                f"{user.display_name} editó un movimiento de {movement.vehicle.display_name}.",
                f"{reverse('history')}?vehicle={movement.vehicle_id}",
            )
        messages.success(request, f"Movimiento de {movement.vehicle.display_name} actualizado.")
        return redirect(safe_next_url(request))
    toll_rules = _build_toll_rules()
    return render(request, "flota/movement_form.html", {"form": form, "next_url": safe_next_url(request), "toll_rules": toll_rules})


@require_app_user
def movement_delete(request, pk):
    movement = get_object_or_404(Movement.objects.select_related("vehicle"), pk=pk)
    if movement.is_deleted:
        messages.info(request, "Ese movimiento ya está marcado como borrado.")
        return redirect(safe_next_url(request))
    if request.method == "POST":
        user = current_app_user(request)
        vehicle = movement.vehicle
        display = vehicle.display_name
        movement.is_deleted = True
        movement.deleted_at = timezone.now()
        movement.deleted_by_name = user.display_name
        movement.delete_reason = request.POST.get("delete_reason", "").strip()
        movement.save(update_fields=["is_deleted", "deleted_at", "deleted_by_name", "delete_reason", "updated_at"])
        recalculate_vehicle_current_km(vehicle)
        notify_admins(
            user,
            "Movimiento borrado",
            f"{user.display_name} marcó como borrado un movimiento de {display}.",
            f"{reverse('history')}?status=deleted",
            movement=movement,
        )
        messages.success(request, f"Movimiento de {display} marcado como borrado.")
        return redirect(safe_next_url(request))
    return render(
        request,
        "flota/movement_confirm_delete.html",
        {"movement": movement, "next_url": safe_next_url(request)},
    )


def selected_toll_vehicles(request):
    """Vehículos pedidos con ?vehiculo=ID (repetible). Los valores inválidos se ignoran."""
    ids = set()
    for value in request.GET.getlist("vehiculo"):
        value = value.strip()
        if value.isascii() and value.isdigit() and len(value) <= 18:
            ids.add(int(value))
    if not ids:
        return []
    return list(Vehicle.objects.filter(pk__in=ids).order_by("name", "identifier"))


def toll_period(request):
    """Período mensual o anual del reporte de peajes; un año imposible vuelve al mes actual."""
    try:
        kind, selected_date, start, end, label = period_from_request(request)
        all_months = kind == "monthly" and request.GET.get("month") == ""
    except (ValueError, OverflowError):
        selected_date = timezone.localdate().replace(day=1)
        start, end = month_period(selected_date.year, selected_date.month)
        label = f"{month_name(selected_date.month)} {selected_date.year}"
        all_months = False
    return selected_date, start, end, label, all_months


def toll_vehicles_label(vehicles):
    return ", ".join(vehicle.display_name for vehicle in vehicles)


def toll_destination_totals(tolls):
    """Count each applicable worksite once per trip, using its canonical name."""
    worksites = list(WorkSite.objects.prefetch_related("toll_vehicles"))
    names = {worksite_match_key(site.name): site.name for site in worksites}
    rules = {worksite_match_key(site.name): {vehicle.pk for vehicle in site.toll_vehicles.all()} for site in worksites}
    totals = {}
    for row in tolls.order_by().values("destination", "vehicle_id").annotate(total=Count("id")):
        lines = {}
        for line in row["destination"].splitlines():
            key = worksite_match_key(line)
            if key:
                lines.setdefault(key, names.get(key, " ".join(line.split())))
        applicable = {key: name for key, name in lines.items() if row["vehicle_id"] in rules.get(key, set())}
        # Legacy/manual tolls have no matching configured worksite rule.
        destinations = applicable or lines or {"": ""}
        for key, name in destinations.items():
            totals.setdefault(key, {"destination": name, "total": 0})["total"] += row["total"]
    return sorted(totals.values(), key=lambda row: (-row["total"], row["destination"].casefold()))


@require_full_access
def toll_dashboard(request):
    selected_vehicles = selected_toll_vehicles(request)
    movements = (
        Movement.objects.active()
        .select_related("vehicle")
        .prefetch_related("remittances")
        .order_by("-departure_at")
    )
    if selected_vehicles:
        movements = movements.filter(vehicle__in=selected_vehicles)
    period_date, start, end, period_label, all_months = toll_period(request)
    month_tolls = movements.filter(is_toll=True, departure_at__gte=start, departure_at__lt=end)
    selected_ids = [vehicle.pk for vehicle in selected_vehicles]
    vehicle_options = (
        Vehicle.objects.filter(
            Q(active=True)
            | Q(movements__is_toll=True, movements__is_deleted=False)
            | Q(pk__in=selected_ids)
        )
        .distinct()
        .order_by("name", "identifier")
    )
    selected_month = "" if all_months else period_date.month
    years = available_years()
    if period_date.year not in years:
        years = sorted({*years, period_date.year}, reverse=True)
    export_query = urlencode(
        {"period": "monthly", "month": selected_month, "year": period_date.year, "vehiculo": selected_ids},
        doseq=True,
    )
    month_totals = month_tolls.aggregate(total=Count("id"), vehicles=Count("vehicle", distinct=True))
    return render(
        request,
        "flota/toll_dashboard.html",
        {
            "recent_movements": movements[:5],
            "recent_tolls": movements.filter(is_toll=True)[:5],
            "months": MONTHS,
            "years": years,
            "selected_month": selected_month,
            "selected_year": period_date.year,
            "vehicle_options": vehicle_options,
            "selected_vehicles": selected_vehicles,
            "selected_vehicle_ids": selected_ids,
            "selected_vehicles_label": toll_vehicles_label(selected_vehicles),
            "export_query": export_query,
            "month_toll_vehicle_count": month_totals["vehicles"],
            "month_toll_total": month_totals["total"],
            "month_toll_destinations": toll_destination_totals(month_tolls),
            "month_toll_label": period_label,
        },
    )


def trash_destination_totals(movements):
    """Viajes con basura por obra: cada línea del destino cuenta una vez por viaje."""
    totals = {}
    for destination in movements.values_list("destination", flat=True):
        lines = {}
        for line in (destination or "").splitlines():
            key = worksite_match_key(line)
            if key:
                lines.setdefault(key, " ".join(line.split()))
        for key, name in (lines or {"": ""}).items():
            totals.setdefault(key, {"destination": name, "total": 0})["total"] += 1
    return sorted(totals.values(), key=lambda row: (-row["total"], row["destination"].casefold()))


@require_full_access
def trash_dashboard(request):
    """Basura: viajes que volvieron con basura, por período, obra y vehículo."""
    today = timezone.localdate()
    year_value = parse_year_value(request.GET.get("year", "").strip()) or today.year
    if "month" in request.GET:
        month_value = parse_int(request.GET.get("month", "").strip(), minimum=1, maximum=12)
    else:
        month_value = today.month
    vehicle_value = parse_int(request.GET.get("vehicle", "").strip())

    movements = Movement.objects.active().filter(has_trash=True, departure_at__year=year_value)
    if month_value is not None:
        movements = movements.filter(departure_at__month=month_value)
    selected_vehicle = Vehicle.objects.filter(pk=vehicle_value).first() if vehicle_value is not None else None
    if selected_vehicle:
        movements = movements.filter(vehicle=selected_vehicle)

    by_vehicle = list(
        movements.order_by().values("vehicle__name", "vehicle__identifier")
        .annotate(total=Count("id")).order_by("-total", "vehicle__name")
    )
    destinations = trash_destination_totals(movements)
    total = movements.count()
    vehicle_options = (
        Vehicle.objects.filter(Q(active=True) | Q(movements__has_trash=True, movements__is_deleted=False))
        .distinct().order_by("name", "identifier")
    )
    years = available_years()
    if year_value not in years:
        years = sorted({*years, year_value}, reverse=True)
    period_label = f"{month_name(month_value)} {year_value}" if month_value else f"Año {year_value}"
    history_query = urlencode({"basura": 1, "year": year_value, "month": month_value or "",
                               "vehicle": selected_vehicle.pk if selected_vehicle else ""})
    return render(
        request,
        "flota/trash_dashboard.html",
        {
            "months": MONTHS,
            "years": years,
            "selected_year": year_value,
            "selected_month": month_value or "",
            "selected_vehicle": selected_vehicle,
            "vehicle_options": vehicle_options,
            "period_label": period_label,
            "trash_total": total,
            "trash_vehicle_count": len(by_vehicle),
            "trash_destinations": destinations,
            "trash_by_vehicle": by_vehicle,
            "recent_trash": movements.select_related("vehicle").prefetch_related("remittances").order_by("-departure_at")[:10],
            "history_query": history_query,
            "export_query": history_query,
        },
    )


@require_full_access
def toll_movement_history(request):
    movements = (
        Movement.objects.active()
        .select_related("vehicle")
        .prefetch_related("remittances")
        .order_by("-departure_at")
    )
    query = request.GET.get("q", "").strip()
    only_tolls = request.GET.get("only_tolls") == "1"
    if query:
        movements = movements.filter(
            Q(vehicle__name__icontains=query)
            | Q(vehicle__identifier__icontains=query)
            | Q(driver_name__icontains=query)
            | Q(destination__icontains=query)
            | Q(toll_load__icontains=query)
            | Q(remittances__number__icontains=query)
        ).distinct()
    if only_tolls:
        movements = movements.filter(is_toll=True)
    page_obj = paginate(request, movements)
    return render(
        request,
        "flota/toll_movement_history.html",
        {"movements": page_obj.object_list, "page_obj": page_obj, "query": query, "only_tolls": only_tolls},
    )


@require_full_access
@require_POST
def toll_mark(request, pk):
    movement = get_object_or_404(
        Movement.objects.active().select_related("vehicle"),
        pk=pk,
    )
    if movement.is_toll:
        messages.info(request, "Ese movimiento ya estaba marcado como peaje.")
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": True, "already_marked": True, "value": "Peaje"}
            )
        return redirect(safe_next_url(request, "toll_dashboard"))

    load = request.POST.get("toll_load", movement.toll_load).strip()
    if len(load) > 240:
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "error": "La carga admite hasta 240 caracteres."}, status=400)
        messages.error(request, "La carga admite hasta 240 caracteres.")
        return redirect(safe_next_url(request, "toll_dashboard"))
    movement.is_toll = True
    movement.toll_load = load
    movement.last_edited_by_name = current_app_user(request).display_name
    movement.last_edited_at = timezone.now()
    movement.save(update_fields=["is_toll", "toll_load", "last_edited_by_name", "last_edited_at", "updated_at"])
    messages.success(request, "Peaje marcado.")
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse(
            {"ok": True, "movement_id": movement.pk, "value": "Peaje"}
        )
    return redirect(safe_next_url(request, "toll_dashboard"))


@require_full_access
def toll_edit(request, pk):
    movement = get_object_or_404(
        Movement.objects.active().select_related("vehicle").prefetch_related("remittances"),
        pk=pk,
    )
    form = MovementTollForm(movement, request.POST or None)
    if request.method == "POST" and form.is_valid():
        movement = form.save(edited_by_name=current_app_user(request).display_name)
        messages.success(
            request,
            "Peaje actualizado." if movement.is_toll else "El movimiento fue retirado de Peajes.",
        )
        return redirect("toll_dashboard")
    return render(
        request,
        "flota/toll_form.html",
        {"form": form, "movement": movement},
    )


def toll_pdf_rows(start, end, vehicles=None):
    movements = movements_started_in_period(start, end, tolls_only=True)
    if vehicles:
        movements = movements.filter(vehicle__in=vehicles)
    return [
        [
            timezone.localtime(movement.departure_at).strftime("%d/%m/%Y"),
            movement.vehicle.display_name,
            movement.remittance_label,
            movement.destination or "Sin obra",
            movement.driver_name,
            movement.toll_load or "Sin detalle",
        ]
        for movement in movements
    ]


def export_filename(prefix, extension="pdf", period_label=None):
    """Nombre seguro por período; conserva el sufijo horario cuando no hay etiqueta."""
    def clean(value):
        text = re.sub(r"\s+", "_", str(value or "").replace("/", "-"))
        return re.sub(r"[_-]{2,}", "_", slugify(text)).strip("_-")

    prefix = clean(prefix)[:60].rstrip("_-") or "exportacion"
    period = clean(period_label)
    extension = clean(extension) or "pdf"
    if period:
        stem = f"{prefix}_{period}"[:180].rstrip("_-")
    else:
        exported_at = timezone.localtime()
        stamp = f"{exported_at.day}-{exported_at.month}-{exported_at:%y-%H%M}"
        stem = f"{prefix}-{stamp}"
    return f"{stem}.{extension}"


def export_table_response(request, title, period_label, headers, rows, filename, widths=None, meta=None):
    from .services.export_names import report_filename
    filename = report_filename(request, title, period_label)
    if export_format(request.GET.get("format")) == "pdf":
        return export_table_pdf(title, period_label, headers, rows, filename, widths=widths)
    return export_table(request.GET.get("format"), title, period_label, headers, rows, filename, widths=widths, meta=meta)


def export_vehicle_usage_response(request, period_label, summary_rows, detail_rows, filename, meta=None):
    from .services.export_names import report_filename
    filename = report_filename(request, "Uso Vehiculos", period_label)
    if export_format(request.GET.get("format")) == "pdf":
        return export_vehicle_usage_pdf(period_label, summary_rows, detail_rows, filename)
    return export_vehicle_usage(request.GET.get("format"), period_label, summary_rows, detail_rows, filename, meta=meta)


@require_full_access
def toll_pdf_export(request):
    _date, start, end, label, _all_months = toll_period(request)
    vehicles = selected_toll_vehicles(request)
    rows = toll_pdf_rows(start, end, vehicles)
    meta = [("Peajes", len(rows))]
    if vehicles:
        meta.append(("Vehículos", toll_vehicles_label(vehicles)))
        label = f"{label} · Vehículos: {toll_vehicles_label(vehicles)}"
    return export_table_response(
        request,
        "Resumen de peajes",
        label,
        ["Fecha", "Patente", "Remito", "Obra", "Chofer", "Carga"],
        rows,
        export_filename("peajes", period_label=label),
        widths=[70, 92, 64, 120, 100, 140],
        meta=meta,
    )


@require_full_access
def vehicle_usage_pdf_export(request):
    _kind, _date, start, end, label = period_from_request(request)
    movements = movements_started_in_period(start, end)
    selected_vehicle = request.GET.get("vehicle")
    selected_vehicle_label = ""
    vehicle_id = parse_int(selected_vehicle, minimum=1) if selected_vehicle else None
    if vehicle_id is not None:
        movements = movements.filter(vehicle_id=vehicle_id)
    movements = list(movements)
    if selected_vehicle:
        selected_vehicle_label = Vehicle.objects.filter(pk=parse_int(selected_vehicle)).values_list("name", "identifier").first() or ""
        if selected_vehicle_label:
            name, identifier = selected_vehicle_label
            selected_vehicle_label = f"{name} ({identifier})" if identifier else name
            label = f"{label} · Vehículo: {selected_vehicle_label}"
    summary = {}
    for movement in movements:
        key = (movement.vehicle.display_name, movement.destination or "Sin obra")
        current = summary.setdefault(key, {"trips": 0, "kilometers": 0})
        current["trips"] += 1
        current["kilometers"] += movement.distance_km or 0

    summary_rows = [
        [
            vehicle,
            destination,
            values["trips"],
            f'{values["kilometers"]} km',
        ]
        for (vehicle, destination), values in sorted(summary.items(), key=lambda item: item[0])
    ]
    detail_rows = [
        [
            timezone.localtime(movement.departure_at).strftime("%d/%m/%Y"),
            timezone.localtime(movement.departure_at).strftime("%H:%M"),
            timezone.localtime(movement.return_at).strftime("%H:%M") if movement.return_at else "En curso",
            movement.vehicle.display_name,
            movement.remittance_label,
            movement.destination or "Sin obra",
            movement.driver_name,
            f"{movement.distance_km} km" if movement.distance_km is not None else "-",
        ]
        for movement in movements
    ]
    return export_vehicle_usage_response(
        request,
        label,
        summary_rows,
        detail_rows,
        export_filename("uso-vehiculos", period_label=label),
        meta=[("Vehículo", selected_vehicle_label or "Todos los vehículos"), ("Viajes", len(detail_rows))],
    )


@require_full_access
def attendance_pdf_export(request):
    _kind, _date, start, end, label = period_from_request(request)
    days = attendance_days_in_period(start, end)
    selected_staff = {parse_int(value, minimum=0) for value in request.GET.getlist("staff")} - {None}
    if selected_staff:
        days = days.filter(staff_member_id__in=selected_staff)
    selected_group = parse_int(request.GET.get("group"), minimum=0)
    if selected_group is not None:
        days = days.filter(staff_member__group_id=selected_group)
    filter_labels = []
    if selected_group is not None:
        group_name = StaffGroup.objects.filter(pk=selected_group).values_list("name", flat=True).first()
        if group_name:
            filter_labels.append(f"Grupo: {group_name}")
    staff_names = []
    if selected_staff:
        staff_names = list(StaffMember.objects.filter(pk__in=selected_staff).order_by("full_name").values_list("full_name", flat=True))
        if staff_names:
            filter_labels.append(f"Personal: {', '.join(staff_names)}")
    days = sorted(
        days,
        key=lambda day: (
            -day.work_date.toordinal(),
            0 if day.exit_was_estimated or not day.exit_at else 1,
            (
                timezone.localtime(day.exit_at).hour,
                timezone.localtime(day.exit_at).minute,
                timezone.localtime(day.exit_at).second,
            ) if day.exit_at and not day.exit_was_estimated else (0, 0, 0),
            day.display_name.casefold(),
            day.dni,
        ),
    )
    rows = [
        [
            day.work_date.strftime("%d/%m/%Y"),
            day.display_name,
            day.staff_member.group.name if day.staff_member and day.staff_member.group else "Sin grupo",
            timezone.localtime(day.entry_at).strftime("%H:%M") if day.entry_at else "-",
            (
                "--"
                if day.exit_was_estimated
                else timezone.localtime(day.exit_at).strftime("%H:%M") if day.exit_at else "--"
            ),
            "Falta salida" if day.exit_was_estimated else day.status_label,
            "--" if day.exit_was_estimated else day.worked_label,
        ]
        for day in days
    ]
    export_label = f"{label} · {' · '.join(filter_labels)}" if filter_labels else label
    return export_table_response(
        request,
        "Asistencia",
        export_label,
        ["Fecha", "Personal", "Grupo", "Entrada", "Salida", "Estado", "Total"],
        rows,
        export_filename("asistencia", period_label=export_label),
        widths=[70, 120, 100, 55, 55, 95, 70],
        meta=[
            ("Grupo", filter_labels[0].replace("Grupo: ", "") if filter_labels and filter_labels[0].startswith("Grupo: ") else "Todos los grupos"),
            ("Personal", ", ".join(staff_names) if staff_names else "Todo el personal"),
            ("Registros", len(rows)),
        ],
    )


def year_month_filter(request):
    """Año y mes opcionales de los historiales; un valor inválido se ignora."""
    year = parse_year_value(request.GET.get("year"))
    month = parse_int(request.GET.get("month"), minimum=1, maximum=12)
    if year and month:
        start, end = month_period(year, month)
        label = f"{month_name(month)} {year}"
    elif year:
        start, end = year_period(year)
        label = str(year)
    else:
        start = end = None
        label = ""
    return {"year": str(year or ""), "month": str(month or ""), "period_label": label, "start": start, "end": end}


def history_years(dates, selected_year=""):
    """Años del selector: los que tienen registros, los cercanos y el elegido."""
    return expanded_years([*dates, *([int(selected_year)] if selected_year else [])])


@require_app_user
def history(request):
    movements = (
        Movement.objects.select_related("vehicle")
        .prefetch_related("remittances")
        .order_by("-departure_at")
    )
    selected_vehicle = request.GET.get("vehicle", "")
    status = request.GET.get("status", "")
    period = year_month_filter(request)

    if selected_vehicle:
        vehicle_id = parse_int(selected_vehicle)
        if vehicle_id is None:
            selected_vehicle = ""
        else:
            movements = movements.filter(vehicle_id=vehicle_id)
    if status == "open":
        movements = movements.open()
    elif status == "closed":
        movements = movements.closed()
    elif status == "deleted":
        movements = movements.deleted()
    if period["start"]:
        movements = history_period_filter(movements, period["start"], period["end"])

    page_obj = paginate(request, movements)
    return render(
        request,
        "flota/history.html",
        {
            "movements": page_obj.object_list,
            "page_obj": page_obj,
            "vehicles": Vehicle.objects.all(),
            "selected_vehicle": selected_vehicle,
            "selected_status": status,
            "period_label": period["period_label"],
            "year": period["year"],
            "years": history_years(Movement.objects.dates("departure_at", "year"), period["year"]),
            "month": period["month"],
            "months": MONTHS,
        },
    )


@require_app_user
def full_history(request):
    movements = Movement.objects.all()
    access_entries = AccessEntry.objects.all()

    selected_year = request.GET.get("year", "").strip()
    selected_month = request.GET.get("month", "").strip()
    selected_day = request.GET.get("day", "").strip()
    selected_vehicle = request.GET.get("vehicle", "").strip()
    selected_driver = request.GET.get("driver", "").strip()
    selected_worksite = request.GET.get("worksite", "").strip()
    selected_remittance = request.GET.get("remittance", "")
    only_trash = request.GET.get("basura") == "1"
    if len(selected_remittance) > 80 or any(c.isspace() for c in selected_remittance) or "," in selected_remittance:
        return HttpResponseBadRequest("El remito admite hasta 80 caracteres, sin espacios ni comas.")

    year_value = parse_year_value(selected_year)
    month_value = parse_int(selected_month, minimum=1, maximum=12)
    day_value = parse_int(selected_day, minimum=1, maximum=31)
    vehicle_value = parse_int(selected_vehicle)
    selected_year = selected_year if year_value is not None else ""
    selected_month = selected_month if month_value is not None else ""
    selected_day = selected_day if day_value is not None else ""
    selected_vehicle = selected_vehicle if vehicle_value is not None else ""

    for field, value in (("year", year_value), ("month", month_value), ("day", day_value)):
        if value is not None:
            movements = movements.filter(**{f"departure_at__{field}": value})
            access_entries = access_entries.filter(**{f"entered_at__{field}": value})

    if vehicle_value is not None:
        movements = movements.filter(vehicle_id=vehicle_value)
        access_entries = access_entries.none()
    if selected_driver:
        movements = movements.filter(Q(driver_name__iexact=selected_driver) | Q(driver_name__istartswith=selected_driver + "\n") | Q(driver_name__iendswith="\n" + selected_driver) | Q(driver_name__icontains="\n" + selected_driver + "\n"))
        access_entries = access_entries.filter(driver_name__iexact=selected_driver)
    if selected_worksite:
        movements = movements.filter(Q(destination__iexact=selected_worksite) | Q(destination__istartswith=selected_worksite + "\n") | Q(destination__iendswith="\n" + selected_worksite) | Q(destination__icontains="\n" + selected_worksite + "\n"))
        access_entries = access_entries.none()

    if selected_remittance:
        movements = movements.filter(remittances__number__icontains=selected_remittance).distinct()
        access_entries = access_entries.none()
    if only_trash:
        movements = movements.filter(has_trash=True)
        access_entries = access_entries.none()
    if request.resolver_match and request.resolver_match.url_name == "full_history_export":
        filter_labels = []
        date_parts = []
        if day_value is not None:
            date_parts.append(f"{day_value:02d}")
        if month_value is not None:
            date_parts.append(month_name(month_value))
        if year_value is not None:
            date_parts.append(str(year_value))
        if date_parts:
            filter_labels.append(" ".join(date_parts))
        if selected_remittance:
            filter_labels.append(f"Remito {selected_remittance}")
        if vehicle_value is not None:
            vehicle = Vehicle.objects.filter(pk=vehicle_value).first()
            filter_labels.append(f"Vehículo {vehicle.display_name if vehicle else vehicle_value}")
        if selected_driver:
            filter_labels.append(f"Chofer {selected_driver}")
        if selected_worksite:
            filter_labels.append(f"Obra {selected_worksite}")
        if only_trash:
            filter_labels.append("Con basura")
        export_label = " · ".join(filter_labels)
        items = combined_activity(movements=movements, access_entries=access_entries)
        rows = [[timezone.localtime(item["departure_at"]).strftime("%d/%m/%Y %H:%M"),
                 item["vehicle_label"], item["driver_name"], item["destination"],
                 ", ".join(remit.number for remit in item["remittances"]) or "S/R",
                 "Sí" if item.get("has_trash") else "", item["status_label"]]
                for item in items]
        title = "Viajes con basura" if only_trash else "Historial completo"
        meta = [("Viajes con basura", len(rows))] if only_trash else None
        return export_table_response(request, title, export_label or "Todos los registros",
            ["Salida / ingreso", "Vehículo", "Choferes", "Destinos", "Remitos", "Basura", "Estado"], rows,
            export_filename("basura" if only_trash else "historial-completo", period_label=export_label), meta=meta)

    try:
        activity_items, has_more, next_cursor = ActivityFeed(
            movements, access_entries, request.GET.get("cursor", "")
        ).page()
    except ValueError:
        return HttpResponseBadRequest("Cursor inválido.")
    if request.GET.get("fragment") == "1":
        params = request.GET.copy()
        for key in ("fragment", "cursor", "pagina"):
            params.pop(key, None)
        request.META["QUERY_STRING"] = params.urlencode()
        return JsonResponse({
            "html": render_to_string("flota/activity_table.html", {"activity_items": activity_items}, request=request),
            "has_more": has_more,
            "next_cursor": next_cursor,
            "count": len(activity_items),
        })

    years = history_years(
        list(Movement.objects.dates("departure_at", "year")) + list(AccessEntry.objects.dates("entered_at", "year")),
        selected_year,
    )
    day_year = year_value or timezone.localdate().year
    day_month = month_value or 1
    days = range(1, monthrange(day_year, day_month)[1] + 1) if month_value else range(1, 32)
    return render(
        request,
        "flota/full_history.html",
        {
            "activity_items": activity_items,
            "has_more": has_more,
            "next_cursor": next_cursor,
            "years": years,
            "months": MONTHS,
            "days": days,
            "vehicles": Vehicle.objects.all().order_by("name", "identifier"),
            "drivers": FrequentDriver.objects.all().order_by("name"),
            "worksites": WorkSite.objects.all().order_by("name"),
            "selected_year": selected_year,
            "selected_month": selected_month,
            "selected_day": selected_day,
            "selected_vehicle": selected_vehicle,
            "selected_driver": selected_driver,
            "selected_worksite": selected_worksite,
            "selected_remittance": selected_remittance,
            "only_trash": only_trash,
        },
    )


@require_full_access
def notifications_list(request):
    user = current_app_user(request)
    if request.method == "POST":
        user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
        messages.success(request, "Notificaciones marcadas como leídas.")
        return redirect("notifications")

    page_obj = paginate(request, user.notifications.select_related("movement__vehicle").order_by("-created_at", "-pk"))
    return render(
        request,
        "flota/notifications.html",
        {"notifications": page_obj.object_list, "page_obj": page_obj},
    )


@require_full_access
def notification_detail(request, pk):
    user = current_app_user(request)
    notification = get_object_or_404(
        Notification.objects.select_related("movement__vehicle"),
        pk=pk,
        recipient=user,
    )
    if not notification.read_at:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    return render(
        request,
        "flota/notification_detail.html",
        {
            "notification": notification,
            "movement_details": notification_movement_details(notification),
        },
    )


@require_full_access
@require_POST
def notification_restore_movement(request, pk):
    user = current_app_user(request)
    notification = get_object_or_404(
        Notification.objects.select_related("movement__vehicle"),
        pk=pk,
        recipient=user,
    )
    if not notification.can_manage_deleted_movement:
        messages.info(request, "Este movimiento ya fue revisado y no se puede restaurar desde esta notificación.")
        return redirect("notification_detail", pk=notification.pk)

    movement = notification.movement
    if movement.return_at is None and Movement.objects.open().filter(vehicle=movement.vehicle).exclude(pk=movement.pk).exists():
        messages.error(
            request,
            "No se puede restaurar porque el vehículo ya tiene otro movimiento abierto. Cerrá ese movimiento e intentá nuevamente.",
        )
        return redirect("notification_detail", pk=notification.pk)

    movement.is_deleted = False
    movement.deleted_at = None
    movement.deleted_by_name = ""
    movement.delete_reason = ""
    movement.save(update_fields=["is_deleted", "deleted_at", "deleted_by_name", "delete_reason", "updated_at"])
    recalculate_vehicle_current_km(movement.vehicle)
    now = timezone.now()
    Notification.objects.filter(movement=movement, resolution="").update(
        resolution=Notification.RESOLUTION_RESTORED,
        resolved_at=now,
        resolved_by_name=user.display_name,
        read_at=now,
    )
    messages.success(request, f"Movimiento de {movement.vehicle.display_name} restaurado.")
    return redirect("notification_detail", pk=notification.pk)


@require_full_access
@require_POST
def notification_purge_movement(request, pk):
    user = current_app_user(request)
    notification = get_object_or_404(
        Notification.objects.select_related("movement__vehicle"),
        pk=pk,
        recipient=user,
    )
    if not notification.can_manage_deleted_movement:
        messages.info(request, "Este movimiento ya fue revisado y no se puede eliminar nuevamente.")
        return redirect("notification_detail", pk=notification.pk)

    movement = notification.movement
    vehicle = movement.vehicle
    display_name = vehicle.display_name
    now = timezone.now()
    Notification.objects.filter(movement=movement, resolution="").update(
        movement_snapshot=movement_notification_snapshot(movement),
        resolution=Notification.RESOLUTION_PURGED,
        resolved_at=now,
        resolved_by_name=user.display_name,
        read_at=now,
    )
    movement.delete()
    recalculate_vehicle_current_km(vehicle)
    messages.success(request, f"Movimiento de {display_name} eliminado definitivamente.")
    return redirect("notification_detail", pk=notification.pk)


@require_full_access
def access_history(request):
    entries = AccessEntry.objects.all().order_by("-entered_at")
    query = request.GET.get("q", "").strip()
    period = year_month_filter(request)

    if query:
        entries = entries.filter(
            Q(driver_name__icontains=query)
            | Q(vehicle_text__icontains=query)
            | Q(notes__icontains=query)
        )
    if period["start"]:
        entries = entries.filter(entered_at__gte=period["start"], entered_at__lt=period["end"])

    page_obj = paginate(request, entries)
    return render(
        request,
        "flota/access_history.html",
        {
            "entries": page_obj.object_list,
            "page_obj": page_obj,
            "query": query,
            "year": period["year"],
            "years": history_years(AccessEntry.objects.dates("entered_at", "year"), period["year"]),
            "month": period["month"],
            "months": MONTHS,
            "period_label": period["period_label"],
        },
    )


@require_full_access
def access_edit(request, pk):
    entry = get_object_or_404(AccessEntry, pk=pk)
    form = AccessEntryEditForm(request.POST or None, instance=entry)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Acceso de {Truncator(entry.vehicle_text).chars(60)} actualizado.")
        return redirect(safe_next_url(request, "access_history"))
    return render(
        request,
        "flota/access_form.html",
        {"form": form, "next_url": safe_next_url(request, "access_history")},
    )


@require_full_access
def access_close(request, pk):
    entry = get_object_or_404(AccessEntry, pk=pk)
    if request.method != "POST":
        return HttpResponseBadRequest("La salida debe registrarse desde el menú de acciones.")
    if entry.exited_at:
        messages.info(request, "Ese acceso ya tiene una salida registrada.")
    else:
        entry.exited_at = timezone.now()
        entry.save(update_fields=["exited_at", "updated_at"])
        messages.success(request, f"Salida registrada para {Truncator(entry.vehicle_text).chars(60)}.")
    return redirect(safe_next_url(request, "access_history"))


@require_full_access
def access_delete(request, pk):
    entry = get_object_or_404(AccessEntry, pk=pk)
    if request.method != "POST":
        return HttpResponseBadRequest("Confirmá la eliminación desde el menú de acciones.")
    vehicle_text = entry.vehicle_text
    entry.delete()
    messages.success(request, f"Acceso de {Truncator(vehicle_text).chars(60)} eliminado.")
    return redirect(safe_next_url(request, "access_history"))


@require_full_access
def reports_dashboard(request):
    today = timezone.localdate()
    attendance_section = request.GET.get("section") == "asistencia"
    vehicle_period = request.GET.get("vehicle_period")
    if request.GET.get("view") == "1" and request.GET.get("period") in {"monthly", "yearly"}:
        vehicle_period = request.GET["period"]
    selected_vehicle = parse_int(request.GET.get("vehicle"), minimum=1)
    if vehicle_period == "monthly" and request.GET.get("month") == "":
        vehicle_period = "yearly"
    if selected_vehicle and vehicle_period in {"monthly", "yearly"}:
        return redirect(
            f"{reverse('report_vehicle', args=[selected_vehicle])}?kind={vehicle_period}&year={request.GET.get('year', today.year)}&month={request.GET.get('month', today.month)}"
        )
    if vehicle_period == "yearly":
        return redirect(f"{reverse('report_yearly')}?year={request.GET.get('year', today.year)}")
    if vehicle_period == "monthly":
        return redirect(
            f"{reverse('report_monthly')}?year={request.GET.get('year', today.year)}&month={request.GET.get('month', today.month)}"
        )
    return render(
        request,
        "flota/reports_dashboard.html",
        {
            "months": MONTHS,
            "current_year": today.year,
            "current_month": today.month,
            "current_date": today,
            "attendance_section": attendance_section,
            "vehicles": Vehicle.objects.filter(active=True).order_by("name"),
            "staff_members": StaffMember.objects.filter(active=True).order_by("full_name"),
            "staff_groups": StaffGroup.objects.filter(active=True).order_by("name"),
        },
    )


@require_full_access
def current_month_report(request):
    today = timezone.localdate()
    return redirect(f"{reverse('report_monthly')}?year={today.year}&month={today.month}")


@require_full_access
def monthly_report(request):
    if request.GET.get("month") == "":
        return redirect(f"{reverse('report_yearly')}?year={parse_year(request)}")
    year, month = parse_month_year(request)
    start, end = month_period(year, month)
    rows = period_report(start, end)
    destination_rows = destination_report(start, end)
    return render(
        request,
        "flota/report_period.html",
        {
            "kind": "monthly",
            "title": "Resumen mensual",
            "period_label": f"{month_name(month)} {year}",
            "rows": rows,
            "destination_rows": destination_rows,
            "months": MONTHS,
            "selected_year": year,
            "selected_month": month,
            "is_current_month": (year, month) == (timezone.localdate().year, timezone.localdate().month),
        },
    )


@require_full_access
def yearly_report(request):
    year = parse_year(request)
    start, end = year_period(year)
    rows = period_report(start, end)
    destination_rows = destination_report(start, end)
    return render(
        request,
        "flota/report_period.html",
        {
            "kind": "yearly",
            "title": "Resumen anual",
            "period_label": str(year),
            "rows": rows,
            "destination_rows": destination_rows,
            "months": MONTHS,
            "selected_year": year,
        },
    )


@require_full_access
def access_monthly_report(request):
    if request.GET.get("month") == "":
        return redirect(f"{reverse('access_report_yearly')}?year={parse_year(request)}")
    year, month = parse_month_year(request)
    start, end = month_period(year, month)
    report = access_report(start, end)
    return render(
        request,
        "flota/access_report.html",
        {
            "kind": "monthly",
            "title": "Entradas de acceso",
            "period_label": f"{month_name(month)} {year}",
            "report": report,
            "months": MONTHS,
            "selected_year": year,
            "selected_month": month,
        },
    )


@require_full_access
def access_yearly_report(request):
    year = parse_year(request)
    start, end = year_period(year)
    report = access_report(start, end)
    return render(
        request,
        "flota/access_report.html",
        {
            "kind": "yearly",
            "title": "Entradas de acceso",
            "period_label": str(year),
            "report": report,
            "months": MONTHS,
            "selected_year": year,
        },
    )


@require_full_access
def vehicle_report(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk)
    kind = request.GET.get("kind", "monthly")
    year = parse_year(request)

    if kind == "yearly":
        start, end = year_period(year)
        period_label = str(year)
        details_url = f"{reverse('history')}?vehicle={vehicle.pk}&year={year}"
        back_url = f"{reverse('report_yearly')}?year={year}"
        breakdown = monthly_breakdown(vehicle, year)
    else:
        month_int = parse_int(request.GET.get("month"), timezone.localdate().month, 1, 12)
        start, end = month_period(year, month_int)
        period_label = f"{month_name(month_int)} {year}"
        details_url = f"{reverse('history')}?vehicle={vehicle.pk}&year={year}&month={month_int}"
        back_url = f"{reverse('report_monthly')}?year={year}&month={month_int}"
        breakdown = []

    stats = vehicle_stats(vehicle, start, end)
    return render(
        request,
        "flota/report_vehicle.html",
        {
            "vehicle": vehicle,
            "kind": kind,
            "period_label": period_label,
            "stats": stats,
            "details_url": details_url,
            "back_url": back_url,
            "breakdown": breakdown,
        },
    )


@require_full_access
def spreadsheet_list(request):
    archives = SpreadsheetArchive.objects.all()
    query = request.GET.get("q", "").strip()
    year = request.GET.get("year", "").strip()
    month = request.GET.get("month", "").strip()

    if query:
        archives = archives.filter(
            Q(title__icontains=query)
            | Q(original_name__icontains=query)
            | Q(notes__icontains=query)
        )
    if parse_year_value(year) is None:
        year = ""
    else:
        archives = archives.filter(period_year=int(year))
    if parse_int(month, minimum=1, maximum=12) is None:
        month = ""
    else:
        archives = archives.filter(period_month=int(month))

    page_obj = paginate(request, archives)
    return render(
        request,
        "flota/spreadsheet_list.html",
        {
            "archives": page_obj.object_list,
            "page_obj": page_obj,
            "query": query,
            "selected_year": year,
            "selected_month": month,
            "months": SpreadsheetArchive.MONTH_CHOICES,
            "years": expanded_years(
                SpreadsheetArchive.objects.exclude(period_year__isnull=True)
                .values_list("period_year", flat=True)
                .distinct()
            ),
        },
    )


@require_full_access
def spreadsheet_upload(request):
    form = SpreadsheetUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        created = form.save()
        messages.success(request, f"Se subieron {len(created)} archivo(s) Excel.")
        return redirect("spreadsheet_list")
    return render(request, "flota/spreadsheet_upload.html", {"form": form})


@require_full_access
def spreadsheet_import_history(request):
    candidates = parse_all_archives()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "import_safe":
            result = import_safe_candidates(candidates)
            messages.success(
                request,
                f"Importados {result['created']} movimientos seguros. Omitidos {result['skipped']} duplicados.",
            )
            return redirect("index")

        if action == "import_manual":
            return import_manual_selection(request, candidates)

    summary = candidate_summary(candidates)
    review_candidates = sorted_review_candidates(candidates)
    safe_candidates = [candidate for candidate in candidates if candidate["status"] == "safe"][:80]
    review_display_count = len(review_candidates)
    return render(
        request,
        "flota/spreadsheet_import_history.html",
        {
            "summary": summary,
            "safe_candidates": safe_candidates,
            "review_candidates": review_candidates,
            "ignored_vehicles": ignored_vehicle_summary(candidates),
            "vehicles": Vehicle.objects.order_by("name"),
            "review_total": summary["review"],
            "review_display_count": review_display_count,
        },
    )


@require_full_access
def spreadsheet_review_candidates(request):
    candidates = parse_all_archives()

    if request.method == "POST" and request.POST.get("action") == "import_manual":
        return import_manual_selection(request, candidates)

    summary = candidate_summary(candidates)
    review_candidates = sorted_review_candidates(candidates)
    return render(
        request,
        "flota/spreadsheet_review_candidates.html",
        {
            "summary": summary,
            "review_candidates": review_candidates,
            "vehicles": Vehicle.objects.order_by("name"),
            "review_total": summary["review"],
            "uncertain_time_count": sum(1 for candidate in candidates if candidate.get("time_is_uncertain")),
        },
    )


@require_full_access
def spreadsheet_detail(request, pk):
    archive = get_object_or_404(SpreadsheetArchive, pk=pk)
    try:
        preview = build_spreadsheet_preview(archive.file.path, archive.extension)
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        preview = {
            "available": False,
            "message": f"No se pudo generar la vista previa: {exc}",
        }
    return render(
        request,
        "flota/spreadsheet_detail.html",
        {"archive": archive, "preview": preview},
    )


@require_full_access
def spreadsheet_edit(request, pk):
    archive = get_object_or_404(SpreadsheetArchive, pk=pk)
    form = SpreadsheetArchiveForm(request.POST or None, instance=archive)
    if request.method == "POST" and form.is_valid():
        archive = form.save()
        messages.success(request, f"Archivo {archive.display_title} actualizado.")
        return redirect("spreadsheet_detail", pk=archive.pk)
    return render(
        request,
        "flota/spreadsheet_form.html",
        {"archive": archive, "form": form},
    )


@require_full_access
def spreadsheet_delete(request, pk):
    archive = get_object_or_404(SpreadsheetArchive, pk=pk)
    if request.method == "POST":
        display_title = archive.display_title
        file_name = archive.file.name
        storage = archive.file.storage
        archive.delete()
        if file_name:
            storage.delete(file_name)
        messages.success(request, f"Archivo {display_title} eliminado.")
        return redirect("spreadsheet_list")
    return render(request, "flota/spreadsheet_confirm_delete.html", {"archive": archive})


@require_full_access
def spreadsheet_download(request, pk):
    archive = get_object_or_404(SpreadsheetArchive, pk=pk)
    if not archive.file:
        raise Http404("Archivo no disponible.")
    return FileResponse(
        archive.file.open("rb"),
        as_attachment=True,
        filename=archive.download_name,
    )


@require_full_access
def database_export(request):
    if settings.DESKTOP_POLICY:
        from .services.backup_policy import available_backups
        return render(request, 'flota/emergency_restore.html', {'copies': available_backups(settings.APP_STORAGE_DIR)})
    from .services.database_safety import backup_info, create_backup, drive_backup_info
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "backup":
            create_backup()
            messages.success(request, "Respaldo completo guardado correctamente.")
            return redirect("database_export")
        if action == "clear_history" and request.POST.get("confirmation") == "BORRAR":
            create_backup()
            from .services.operational_reset import clear_operational_history
            clear_operational_history()
            messages.success(request, "Se eliminaron asistencia, movimientos, peajes, hormigón y accesos externos.")
            return redirect("database_export")
        if action == "clear_all" and request.POST.get("confirmation") == "BORRAR TODO":
            create_backup()
            from .services.operational_reset import clear_all_managed_data
            clear_all_managed_data()
            messages.success(request, "Se eliminaron los datos de trabajo. Los usuarios y la configuración se conservaron.")
            return redirect("database_export")
        messages.error(request, "Escribí la confirmación solicitada para continuar.")
        return redirect("database_export")
    return render(
        request,
        "flota/desktop_admin.html",
        {
            "page_title": "Respaldo",
            "mode": "backup",
            "backup": backup_info(),
            "drive_backup": drive_backup_info(),
        },
    )


@require_full_access
@transaction.non_atomic_requests
def database_import(request):
    if settings.DESKTOP_POLICY:
        return redirect('database_restore')
    if settings.SHARED_DATA:
        return render(request, "flota/shared_maintenance.html", status=409)
    if request.method == "POST":
        uploaded = request.FILES.get("database_file")
        if not uploaded:
            return HttpResponseBadRequest("Seleccioná una base de datos para importar.")
        suffix = Path(uploaded.name).suffix.lower()
        if suffix not in {".db", ".sqlite", ".sqlite3"}:
            return HttpResponseBadRequest("El archivo debe ser una base SQLite (.db).")
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
            for chunk in uploaded.chunks():
                temporary.write(chunk)
            temporary_path = Path(temporary.name)
        try:
            from .services.database_safety import create_backup, replace_database
            create_backup()
            replace_database(temporary_path, "importación administrativa")
        except Exception:
            messages.error(request, "No se pudo importar la base de datos. Revisá el archivo e intentá nuevamente.")
            return redirect("database_import")
        finally:
            temporary_path.unlink(missing_ok=True)
        logout_app_user(request)
        messages.success(request, "La base fue importada correctamente. Ingresá nuevamente para actualizar la aplicación.")
        return redirect("login")
    return render(request, "flota/desktop_admin.html", {"page_title": "Importar respaldo", "mode": "import"})


@require_full_access
@transaction.non_atomic_requests
def database_restore(request):
    if settings.DESKTOP_POLICY:
        from .services.backup_policy import available_backups, selected_backup
        if request.method == 'POST':
            try:
                source = selected_backup(settings.APP_STORAGE_DIR, request.POST.get('backup_id', ''))
            except ValueError:
                return HttpResponseBadRequest('La copia seleccionada no está disponible.')
            response = HttpResponse('Preparando la restauración…', status=202)
            response['X-Futuro-Restore'] = str(source)
            return response
        return render(request, 'flota/emergency_restore.html', {'copies': available_backups(settings.APP_STORAGE_DIR)})
    if settings.SHARED_DATA:
        return render(request, "flota/shared_maintenance.html", status=409)
    from .services.database_safety import backup_info, replace_database
    backup = backup_info()
    if request.method == "POST":
        if not backup["exists"] or not backup["valid"]:
            messages.error(request, "No hay un respaldo íntegro disponible para restaurar.")
            return redirect("database_restore")
        try:
            replace_database(backup["path"], "restauración de respaldo")
        except Exception:
            messages.error(request, "No se pudo restaurar el respaldo.")
            return redirect("database_restore")
        logout_app_user(request)
        messages.success(request, "El respaldo fue restaurado. Ingresá nuevamente para actualizar la aplicación.")
        return redirect("login")
    return render(request, "flota/desktop_admin.html", {"page_title": "Restaurar respaldo", "mode": "restore", "backup": backup})


@require_full_access
def supplier_create_catalog(request):
    suggested_name = request.POST.get("suggested_name", "").strip()
    if request.method == "POST" and suggested_name:
        form = SupplierForm({"name": suggested_name, "active": True})
        if form.is_valid():
            supplier = form.save()
            messages.success(request, f"Proveedor {supplier.name} agregado a los proveedores habituales.")
        else:
            messages.error(request, "No se pudo agregar el proveedor sugerido. Es posible que ya exista.")
        return redirect("supplier_catalog")
    form = SupplierForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        supplier = form.save()
        messages.success(request, f"Proveedor {supplier.name} guardado.")
        return redirect("supplier_catalog")
    return render(request, "flota/supplier_catalog_form.html", {"form": form, "title": "Nuevo proveedor"})


@require_full_access
def supplier_edit_catalog(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    form = SupplierForm(request.POST or None, instance=supplier)
    if request.method == "POST" and form.is_valid():
        supplier = form.save()
        messages.success(request, f"Proveedor {supplier.name} actualizado.")
        return redirect("supplier_catalog")
    return render(request, "flota/supplier_catalog_form.html", {"form": form, "title": "Editar proveedor"})


@require_full_access
def supplier_delete_catalog(request, pk):
    return _delete_catalog_item(request, Supplier, pk, "Proveedor", "supplier_catalog")


@require_full_access
def supplier_toggle_active(request, pk):
    return _toggle_catalog_item(request, Supplier, pk, "Proveedor", "supplier_catalog")


