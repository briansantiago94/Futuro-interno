from calendar import monthrange
from datetime import date, datetime, time, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_date

from .constants import MONTHS
from .models import AccessEntry, AttendanceDay, Movement, Vehicle


# Años admitidos en filtros y fechas pedidas por URL: fuera de este rango se ignoran.
MIN_YEAR = 1900
MAX_YEAR = 2100




def aware_day_start(value):
    return timezone.make_aware(datetime.combine(value, time.min), timezone.get_current_timezone())


def month_period(year, month):
    start_date = date(year, month, 1)
    if month == 12:
        end_date = date(year + 1, 1, 1)
    else:
        end_date = date(year, month + 1, 1)
    return aware_day_start(start_date), aware_day_start(end_date)


def year_period(year):
    return aware_day_start(date(year, 1, 1)), aware_day_start(date(year + 1, 1, 1))


def month_name(month):
    return dict(MONTHS).get(int(month), "")


def expanded_years(values=()):
    """Años útiles aunque todavía no existan registros en todos ellos."""
    current_year = timezone.localdate().year
    years = set(range(current_year - 5, current_year + 2))
    years.update(value.year if hasattr(value, "year") else int(value) for value in values)
    return sorted(years, reverse=True)


def available_years():
    return expanded_years(Movement.objects.active().dates("departure_at", "year"))


def movements_for_period(start, end):
    return (
        Movement.objects.overlapping(start, end)
        .select_related("vehicle")
        .prefetch_related("remittances")
    )


def vehicles_with_usage(start, end):
    movement_vehicle_ids = movements_for_period(start, end).values_list("vehicle_id", flat=True)
    return Vehicle.objects.filter(id__in=movement_vehicle_ids).order_by("name")


def movement_use_dates(movement, start, end):
    start_day = max(timezone.localtime(movement.departure_at).date(), timezone.localtime(start).date())
    if movement.return_at:
        movement_end_day = timezone.localtime(movement.return_at).date()
    else:
        movement_end_day = timezone.localdate()
    end_day = min(movement_end_day, (timezone.localtime(end) - timedelta(days=1)).date())
    if end_day < start_day:
        return set()
    return {start_day + timedelta(days=offset) for offset in range((end_day - start_day).days + 1)}


def destination_label(movement):
    return movement.destination.strip() or "Sin destino"


def summarize_destinations(movements):
    grouped = {}
    for movement in movements:
        labels = list(dict.fromkeys(line.strip() for line in movement.destination.splitlines() if line.strip())) or ["Sin destino"]
        for label in labels:
            row = grouped.setdefault(
                label,
                {
                    "destination": label,
                    "movement_count": 0,
                    "finished_count": 0,
                    "open_count": 0,
                    "km_total": 0,
                },
            )
            row["movement_count"] += 1
            if movement.is_open:
                row["open_count"] += 1
            else:
                row["finished_count"] += 1
                row["km_total"] += movement.distance_km or 0
    return sorted(
        grouped.values(),
        key=lambda row: (-row["movement_count"], row["destination"]),
    )


def vehicle_stats(vehicle, start, end, movements=None):
    movements = list(vehicle.movements.overlapping(start, end).prefetch_related("remittances")) if movements is None else movements
    finished = [movement for movement in movements if not movement.is_open]
    open_movements = [movement for movement in movements if movement.is_open]
    km_total = sum(movement.distance_km or 0 for movement in finished)
    average = km_total / len(finished) if finished else 0
    days = set()
    months = set()

    for movement in movements:
        for used_date in movement_use_dates(movement, start, end):
            days.add(used_date)
            months.add((used_date.year, used_date.month))

    return {
        "vehicle": vehicle,
        "movement_count": len(movements),
        "finished_count": len(finished),
        "open_count": len(open_movements),
        "km_total": km_total,
        "average_km": average,
        "days_with_usage": len(days),
        "months_with_usage": len(months),
        "destinations": summarize_destinations(movements),
    }


def period_report(start, end):
    grouped = {}
    for movement in movements_for_period(start, end):
        vehicle, rows = grouped.setdefault(movement.vehicle_id, (movement.vehicle, []))
        rows.append(movement)
    return [vehicle_stats(vehicle, start, end, rows)
            for vehicle, rows in sorted(grouped.values(), key=lambda item: (item[0].name, item[0].pk))]


def destination_report(start, end):
    return summarize_destinations(list(movements_for_period(start, end)))


def access_entries_for_period(start, end):
    return AccessEntry.objects.filter(entered_at__gte=start, entered_at__lt=end).order_by("-entered_at")


def access_report(start, end):
    entries = list(access_entries_for_period(start, end))
    vehicles = {}
    drivers = {}
    days = set()
    for entry in entries:
        vehicles[entry.vehicle_text] = vehicles.get(entry.vehicle_text, 0) + 1
        drivers[entry.driver_name] = drivers.get(entry.driver_name, 0) + 1
        days.add(timezone.localtime(entry.entered_at).date())

    return {
        "entries": entries,
        "total_entries": len(entries),
        "vehicle_count": len(vehicles),
        "driver_count": len(drivers),
        "days_with_entries": len(days),
        "vehicles": sorted(vehicles.items(), key=lambda item: (-item[1], item[0])),
        "drivers": sorted(drivers.items(), key=lambda item: (-item[1], item[0])),
    }


def monthly_breakdown(vehicle, year):
    rows = []
    for month, label in MONTHS:
        start, end = month_period(year, month)
        stats = vehicle_stats(vehicle, start, end)
        if stats["movement_count"]:
            rows.append(
                {
                    "month": month,
                    "label": label,
                    **stats,
                }
            )
    return rows


def parse_int(value, default=None, minimum=None, maximum=None):
    """Entero de un parámetro GET o POST; lo inválido o fuera de rango vuelve al valor por defecto."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
        return default
    return number


def parse_year_value(value, default=None):
    return parse_int(value, default, MIN_YEAR, MAX_YEAR)


def safe_parse_date(value):
    """Fecha AAAA-MM-DD válida y dentro de los años admitidos, o None."""
    try:
        parsed = parse_date(str(value or "").strip())
    except ValueError:
        return None
    if parsed and not MIN_YEAR <= parsed.year <= MAX_YEAR:
        return None
    return parsed


def parse_month_year(request):
    today = timezone.localdate()
    year = parse_year_value(request.GET.get("year"), today.year)
    month = parse_int(request.GET.get("month"), today.month, 1, 12)
    return year, month


def parse_year(request):
    return parse_year_value(request.GET.get("year"), timezone.localdate().year)


def optional_month_period(request):
    """Mes pedido, o el año completo si el mes llega vacío; lo inválido vuelve al mes actual."""
    today = timezone.localdate()
    month_raw = request.GET.get("month", str(today.month)).strip()
    month = parse_int(month_raw, minimum=1, maximum=12) if month_raw else None
    year = parse_year_value(request.GET.get("year", today.year))
    if year is None or (month_raw and month is None):
        month, year = today.month, today.year
    start, end = month_period(year, month) if month else year_period(year)
    label = f"{month_name(month)} {year}" if month else f"Todos los meses de {year}"
    return month, year, start, end, label


def period_from_request(request, prefix=""):
    """Obtiene un período diario, semanal o mensual desde un formulario GET."""
    today = timezone.localdate()
    kind = request.GET.get(f"{prefix}period", "monthly")
    month_value = request.GET.get(f"{prefix}month")
    if kind == "yearly":
        # Anual equivale a "todos los meses" del año elegido.
        kind, month_value = "monthly", ""
    if kind not in {"daily", "weekly", "monthly"}:
        kind = "monthly"

    # Un campo oculto puede seguir presente en la URL. Sólo la opción diaria
    # debe leerlo; mensual y semanal se calculan siempre con mes y año.
    selected_date = (
        safe_parse_date(request.GET.get(f"{prefix}date_from"))
        or safe_parse_date(request.GET.get(f"{prefix}date"))
        if kind == "daily"
        else None
    )
    all_months = kind == "monthly" and month_value == ""
    selected_year = parse_year_value(request.GET.get(f"{prefix}year", today.year))
    selected_month = parse_int(month_value or today.month)
    if selected_year is None or selected_month is None:
        selected_year, selected_month = today.year, today.month
    if not 1 <= selected_month <= 12:
        selected_month = today.month
    if kind in {"monthly", "weekly"}:
        selected_date = date(selected_year, selected_month, 1)
    selected_date = selected_date or today
    if kind == "daily":
        selected_end_date = safe_parse_date(request.GET.get(f"{prefix}date_to")) or selected_date
        if selected_end_date < selected_date:
            selected_end_date = selected_date
        start = aware_day_start(selected_date)
        end = aware_day_start(selected_end_date + timedelta(days=1))
        label = selected_date.strftime("%d/%m/%Y")
        if selected_end_date != selected_date:
            label = f"{label} al {selected_end_date:%d/%m/%Y}"
    elif kind == "weekly":
        week = parse_int(request.GET.get(f"{prefix}week", "1"), 1)
        week_count = (monthrange(selected_date.year, selected_date.month)[1] + 6) // 7
        week = min(max(week, 1), week_count)
        week_start = date(selected_date.year, selected_date.month, 1) + timedelta(days=(week - 1) * 7)
        month_end = date(selected_date.year, selected_date.month, monthrange(selected_date.year, selected_date.month)[1]) + timedelta(days=1)
        start = aware_day_start(week_start)
        end = min(start + timedelta(days=7), aware_day_start(month_end))
        label = f"Semana {week} de {month_name(selected_date.month)} {selected_date.year}"
    elif all_months:
        start, end = year_period(selected_year)
        selected_date = date(selected_year, 1, 1)
        label = f"Todos los meses de {selected_year}"
    else:
        start, end = month_period(selected_date.year, selected_date.month)
        label = f"{month_name(selected_date.month)} {selected_date.year}"
    return kind, selected_date, start, end, label


def movements_started_in_period(start, end, tolls_only=False):
    movements = Movement.objects.active().filter(departure_at__gte=start, departure_at__lt=end)
    if tolls_only:
        movements = movements.filter(is_toll=True)
    return movements.select_related("vehicle").prefetch_related("remittances").order_by("-departure_at")


def attendance_days_in_period(start, end):
    start_date = timezone.localtime(start).date()
    end_date = timezone.localtime(end).date()
    return (
        AttendanceDay.objects.filter(work_date__gte=start_date, work_date__lt=end_date)
        .select_related("staff_member", "staff_member__group")
        .order_by("-work_date", "name_snapshot", "dni")
    )
