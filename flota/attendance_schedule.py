"""Reglas configurables para evaluar la asistencia por jornada asignada."""
import json
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from .services.paths import settings_file


DEFAULT_SCHEDULES = {
    "morning": {"label": "Mañana (07:30 a 16:00)", "horaEntrada": "07:30", "horaSalida": "16:00", "toleranciaEntrada": 10, "toleranciaSalida": 5},
    "afternoon": {"label": "Tarde (16:00 a 22:00)", "horaEntrada": "16:00", "horaSalida": "22:00", "toleranciaEntrada": 5, "toleranciaSalida": 5},
    "night_0710": {"label": "Noche (22:00 a 07:10)", "horaEntrada": "22:00", "horaSalida": "07:10", "toleranciaEntrada": 5, "toleranciaSalida": 5},
    "night_0720": {"label": "Noche (22:00 a 07:20)", "horaEntrada": "22:00", "horaSalida": "07:20", "toleranciaEntrada": 5, "toleranciaSalida": 5},
    "weekend_guard": {"label": "Guardia 24 hs (06:00 a 06:00)", "horaEntrada": "06:00", "horaSalida": "06:00", "toleranciaEntrada": 10, "toleranciaSalida": 5},
}


def schedules():
    try:
        from .services.paths import load_local_settings
        data = load_local_settings() if getattr(settings, "CLOUD_MODE", False) else json.loads(settings_file().read_text(encoding="utf-8-sig"))
        configured = data.get("attendance_schedules", {})
    except (OSError, json.JSONDecodeError):
        configured = {}
    return {key: {**definition, **configured.get(key, {})} for key, definition in DEFAULT_SCHEDULES.items()}


def is_weekend_guard(member, work_date):
    """La guardia es una asignación secundaria, válida solo sábados y domingos."""
    return bool(member and getattr(member, "weekend_guard", False) and work_date and work_date.weekday() in (5, 6))


def schedule_for(member, work_date=None, *, definitions=None):
    definitions = schedules() if definitions is None else definitions
    if is_weekend_guard(member, work_date):
        return definitions["weekend_guard"]
    return definitions.get(getattr(member, "work_schedule", "morning"), definitions["morning"])


def schedule_label(member, work_date=None):
    return schedule_for(member, work_date)["label"]


def time_value(value):
    return datetime.strptime(value, "%H:%M").time()


def scheduled_datetimes(work_date, definition):
    zone = timezone.get_current_timezone()
    entry = timezone.make_aware(datetime.combine(work_date, time_value(definition["horaEntrada"])), zone)
    exit_at = timezone.make_aware(datetime.combine(work_date, time_value(definition["horaSalida"])), zone)
    if exit_at <= entry:
        exit_at += timedelta(days=1)
    return entry, exit_at


def evaluate_attendance(day, member=None, *, definitions=None):
    """Evalúa con datetime completos; nunca deduce la jornada desde una fichada."""
    member = member or day.staff_member
    definition = schedule_for(member, day.work_date, definitions=definitions)
    expected_entry, expected_exit = scheduled_datetimes(day.work_date, definition)
    late_minutes = 0
    early_minutes = 0
    entry_warning = None
    exit_warning = None

    if day.entry_at:
        late_minutes = max(0, int((day.entry_at - expected_entry).total_seconds() // 60))
        if late_minutes > int(definition["toleranciaEntrada"]):
            entry_warning = {"kind": "late", "message": "Entró tarde", "registered": timezone.localtime(day.entry_at).strftime("%H:%M"), "expected": definition["horaEntrada"], "minutes": late_minutes}

    if day.exit_at:
        early_minutes = max(0, int((expected_exit - day.exit_at).total_seconds() // 60))
        if early_minutes > int(definition["toleranciaSalida"]):
            exit_warning = {"kind": "early", "message": "Salió antes", "registered": timezone.localtime(day.exit_at).strftime("%H:%M"), "expected": definition["horaSalida"], "minutes": early_minutes}

    if day.entry_at and not day.exit_at:
        status = "En curso"
    elif entry_warning and exit_warning:
        status = "Llegada tarde + salida anticipada"
    elif entry_warning:
        status = "Llegada tarde"
    elif exit_warning:
        status = "Salida anticipada"
    else:
        status = "Correcta"

    return {"schedule": definition, "schedule_label": definition["label"], "status": status, "warnings": [warning for warning in (entry_warning, exit_warning) if warning]}
