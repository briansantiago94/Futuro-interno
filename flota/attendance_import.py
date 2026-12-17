import re
import hashlib
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.utils import timezone
from django.db import connection, transaction

from .attendance_schedule import schedule_for, scheduled_datetimes
from .punch_classifier import ENTRY, EXIT, classify, device_state_from_code
from .models import AttendanceDay, AttendanceImport, AttendancePunch, DeletedPunch, StaffMember


ENTRY_START = time(6, 0)
ENTRY_END = time(12, 0)
EXIT_START = time(12, 0)
EARLY_NIGHT_EXIT_END = time(5, 0)
MORNING_ENTRY_START = time(5, 0)
MORNING_ENTRY_END = time(9, 30)
AFTERNOON_ENTRY_START = time(14, 30)
AFTERNOON_ENTRY_END = time(17, 30)
NIGHT_ENTRY_START = time(20, 30)
NIGHT_EXPECTED_EXIT = time(7, 0)
DAY_EXPECTED_EXIT = time(16, 0)
AFTERNOON_EXPECTED_EXIT = time(22, 0)
MIN_COMPACT_DATE_YEAR = 1900
MAX_COMPACT_DATE_YEAR = 2100


def normalize_dni(value):
    return "".join(char for char in str(value) if char.isdigit())


def decode_file_bytes(raw_bytes):
    for encoding in ("utf-8-sig", "cp1252", "latin1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin1", errors="ignore")


def valid_date(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_year(value):
    year = int(value)
    if year < 100:
        return 2000 + year
    return year


def parse_date_from_line(line):
    for day, month, year in re.findall(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b", line):
        parsed = valid_date(parse_year(year), int(month), int(day))
        if parsed:
            return parsed

    for year, month, day in re.findall(r"\b(\d{4})[/-](\d{1,2})[/-](\d{1,2})\b", line):
        parsed = valid_date(int(year), int(month), int(day))
        if parsed:
            return parsed

    for token in re.findall(r"\b\d{8}\b", line):
        parsed = compact_date(token)
        if parsed:
            return parsed

    return None


def compact_date(token):
    year_first_year = int(token[:4])
    if MIN_COMPACT_DATE_YEAR <= year_first_year <= MAX_COMPACT_DATE_YEAR:
        year_first = valid_date(year_first_year, int(token[4:6]), int(token[6:8]))
        if year_first:
            return year_first

    day_first_year = int(token[4:8])
    if MIN_COMPACT_DATE_YEAR <= day_first_year <= MAX_COMPACT_DATE_YEAR:
        return valid_date(day_first_year, int(token[2:4]), int(token[:2]))
    return None


def looks_like_date_token(token):
    return len(token) == 8 and compact_date(token) is not None


def parse_time_from_line(line):
    for hour, minute, second in re.findall(r"\b([01]?\d|2[0-3])[:.hH]([0-5]\d)(?::([0-5]\d))?\b", line):
        return time(int(hour), int(minute), int(second or 0))

    for token in re.findall(r"\b\d{3,6}\b", line):
        parsed = compact_time(token)
        if parsed:
            return parsed

    return None


def compact_time(token):
    if len(token) == 3:
        hour = int(token[:1])
        minute = int(token[1:3])
        second = 0
    elif len(token) == 4:
        hour = int(token[:2])
        minute = int(token[2:4])
        second = 0
    elif len(token) == 6:
        hour = int(token[:2])
        minute = int(token[2:4])
        second = int(token[4:6])
    else:
        return None

    if 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59:
        return time(hour, minute, second)
    return None


def line_without_datetime_tokens(line):
    cleaned = re.sub(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", " ", line)
    cleaned = re.sub(r"\b\d{4}[/-]\d{1,2}[/-]\d{1,2}\b", " ", cleaned)
    cleaned = re.sub(r"\b([01]?\d|2[0-3])[:.hH][0-5]\d(?::[0-5]\d)?\b", " ", cleaned)
    return cleaned


def parse_dni_from_line(line):
    cleaned_line = line_without_datetime_tokens(line)
    candidates = [
        normalize_dni(match)
        for match in re.findall(r"\b\d{1,12}\b", cleaned_line)
        if not looks_like_date_token(match)
    ]
    if not candidates:
        candidates = [
            normalize_dni(match)
            for match in re.findall(r"\b\d{7,12}\b", line)
            if not looks_like_date_token(match)
        ]

    # Un ID puede tener un solo dígito. Si la línea contiene otros números,
    # por ejemplo un contador seguido del ID real, se toma el identificador más
    # largo, sin consultar ni inferir IDs registrados.
    return max(candidates, key=len) if candidates else ""


def looks_like_attendance_punch_line(line):
    return bool(parse_date_from_line(line) and parse_time_from_line(line))


def looks_like_person_name(value):
    return len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", value)) >= 2


def classify_punch(punched_time):
    if ENTRY_START <= punched_time < ENTRY_END:
        return AttendancePunch.ENTRY
    if punched_time >= EXIT_START:
        return AttendancePunch.EXIT
    return AttendancePunch.UNKNOWN


def is_weekend_day(work_date):
    return work_date.weekday() in (5, 6)


def is_weekend_24h_entry(punched_at, staff_member=None):
    local_punched_at = timezone.localtime(punched_at)
    return (
        bool(staff_member and getattr(staff_member, "weekend_guard", False))
        and is_weekend_day(local_punched_at.date())
        and time(2, 0) <= local_punched_at.time() <= time(11, 0)
    )


def is_normal_entry_time(punched_at, staff_member=None):
    punched_time = timezone.localtime(punched_at).time()
    return (
        is_weekend_24h_entry(punched_at, staff_member)
        or MORNING_ENTRY_START <= punched_time <= MORNING_ENTRY_END
        or AFTERNOON_ENTRY_START <= punched_time <= AFTERNOON_ENTRY_END
        or punched_time >= NIGHT_ENTRY_START
    )


def work_date_for_exit_without_entry(punch, staff_member=None):
    local_punched_at = timezone.localtime(punch.punched_at)
    if not staff_member:
        return local_punched_at.date() - timedelta(days=1) if local_punched_at.time() < EARLY_NIGHT_EXIT_END else local_punched_at.date()
    definition = schedule_for(staff_member, local_punched_at.date())
    candidates = [local_punched_at.date() - timedelta(days=1), local_punched_at.date()]
    return min(candidates, key=lambda candidate: abs((local_punched_at - scheduled_datetimes(candidate, definition)[1]).total_seconds()))


def set_punch_type(punch, punch_type, dirty=None):
    if punch.punch_type != punch_type:
        punch.punch_type = punch_type
        if dirty is not None:
            dirty.append(punch)
        else:
            punch.save(update_fields=["punch_type"])


def aware_datetime(work_date, punched_time):
    combined = datetime.combine(work_date, punched_time)
    return timezone.make_aware(combined, timezone.get_current_timezone())


def expected_exit_datetime(entry_punch, staff_member=None):
    local_entry = timezone.localtime(entry_punch.punched_at)
    if staff_member:
        return scheduled_datetimes(local_entry.date(), schedule_for(staff_member, local_entry.date()))[1]
    entry_time = local_entry.time()
    if entry_time >= NIGHT_ENTRY_START or entry_time < EARLY_NIGHT_EXIT_END:
        return aware_datetime(local_entry.date() + timedelta(days=1), NIGHT_EXPECTED_EXIT)
    if entry_time >= AFTERNOON_ENTRY_START:
        return aware_datetime(local_entry.date(), AFTERNOON_EXPECTED_EXIT)
    return aware_datetime(local_entry.date(), DAY_EXPECTED_EXIT)


def parse_attendance_lines(raw_bytes, fallback_date=None):
    text = decode_file_bytes(raw_bytes)
    parsed = []
    skipped = []

    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue

        dni = parse_dni_from_line(line)
        work_date = parse_date_from_line(line) or fallback_date
        punched_time = parse_time_from_line(line)

        if not dni or not work_date or not punched_time:
            skipped.append(
                {
                    "line_number": line_number,
                    "raw_line": raw_line,
                    "reason": "No se pudo leer ID, fecha u hora.",
                }
            )
            continue

        punched_at = aware_datetime(work_date, punched_time)
        parsed.append(
            {
                "line_number": line_number,
                "raw_line": raw_line,
                "dni": dni,
                "punched_at": punched_at,
                "punch_type": classify_punch(punched_time),
                "device_state": device_state_from_line(line),
            }
        )

    return parsed, skipped


DAT_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")


def device_state_from_line(line):
    """Botón apretado en las líneas DAT del reloj: ID, fecha, terminal, estado, verificación, código."""
    parts = [part.strip() for part in line.split("\t")]
    if len(parts) == 6 and DAT_DATETIME.fullmatch(parts[1]) and parts[3].isdigit():
        return device_state_from_code(parts[3])
    return ""


def lock_attendance_ids(ids):
    """Transaction-scoped locks work with Supabase transaction pooling too."""
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            for dni in sorted(set(ids)):
                key = int.from_bytes(hashlib.blake2b(('attendance:' + dni).encode(), digest_size=8).digest(), 'big', signed=True)
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [key])


@transaction.atomic
def deleted_punch_keys(parsed):
    """(ID, momento) de las fichadas del lote que alguien borró a mano."""
    if not parsed:
        return set()
    return set(DeletedPunch.objects.filter(
        dni__in={item["dni"] for item in parsed},
        punched_at__in=[item["punched_at"] for item in parsed],
    ).values_list("dni", "punched_at"))


@transaction.atomic
def delete_punch(punch, by_name=""):
    """Borra una fichada sin tocar su fecha ni las demás: recalcula los días de esa persona
    (cada fichada sigue en su día) y deja la marca para que no vuelva a cargarse."""
    lock_attendance_ids([punch.dni])
    DeletedPunch.objects.get_or_create(dni=punch.dni, punched_at=punch.punched_at,
                                       defaults={"deleted_by_name": by_name[:150]})
    import_id = punch.source_import_id
    punch.delete()
    rebuild_attendance_days_for_dni(punch.dni)
    if import_id:
        refresh_attendance_import_counts([import_id])


def import_attendance_punches(attendance_import, raw_bytes, fallback_date=None, *, parsed_punches=None):
    staff_by_dni = {member.dni: member for member in StaffMember.objects.all()}
    parsed, skipped = (parsed_punches, []) if parsed_punches is not None else parse_attendance_lines(raw_bytes, fallback_date)
    lock_attendance_ids(item['dni'] for item in parsed)
    imported_count = 0
    duplicate_count = 0
    affected_dnis = set()
    unknown_people = set()
    deleted = deleted_punch_keys(parsed)

    for item in parsed:
        if (item["dni"], item["punched_at"]) in deleted:
            # Borrada a mano: aunque el reloj la siga teniendo, no vuelve a cargarse.
            duplicate_count += 1
            continue
        staff_member = staff_by_dni.get(item["dni"])
        if staff_member is None:
            unknown_people.add(item["dni"])

        punch, created = AttendancePunch.objects.get_or_create(
            dni=item["dni"],
            punched_at=item["punched_at"],
            defaults={
                "staff_member": staff_member,
                "punch_type": item["punch_type"],
                "source_import": attendance_import,
                "source_line": item["line_number"],
                "raw_line": item["raw_line"][:500],
                "device_state": item.get("device_state", ""),
            },
        )
        if created:
            imported_count += 1
        else:
            duplicate_count += 1
            update_fields = []
            if staff_member and punch.staff_member_id != staff_member.pk:
                punch.staff_member = staff_member
                update_fields.append("staff_member")
            if not punch.raw_line:
                punch.raw_line = item["raw_line"][:500]
                update_fields.append("raw_line")
            if punch.source_line is None:
                punch.source_line = item["line_number"]
                update_fields.append("source_line")
            # Una carga posterior (por ejemplo el DAT del reloj) completa el botón que faltaba.
            if not punch.device_state and item.get("device_state"):
                punch.device_state = item["device_state"]
                update_fields.append("device_state")
            if update_fields:
                punch.save(update_fields=update_fields)
        affected_dnis.add(punch.dni)

    for dni in affected_dnis:
        rebuild_attendance_days_for_dni(dni, attendance_import)

    attendance_import.total_lines = len(parsed) + len(skipped)
    attendance_import.imported_punches = imported_count
    attendance_import.duplicate_punches = duplicate_count
    attendance_import.skipped_lines = len(skipped)
    attendance_import.unknown_people = len(unknown_people)
    attendance_import.save(
        update_fields=[
            "total_lines",
            "imported_punches",
            "duplicate_punches",
            "skipped_lines",
            "unknown_people",
        ]
    )
    return {
        "parsed": len(parsed),
        "imported": imported_count,
        "duplicates": duplicate_count,
        "skipped": len(skipped),
        "unknown_people": len(unknown_people),
    }


@transaction.atomic
def rebuild_attendance_days_for_dni(dni, attendance_import=None):
    lock_attendance_ids([dni])
    staff_member = StaffMember.objects.select_related("group").filter(dni=dni).first()
    punches = list(
        AttendancePunch.objects.filter(dni=dni)
        .select_related("source_import")
        .order_by("punched_at", "id")
    )

    AttendanceDay.objects.filter(dni=dni).delete()
    if not punches:
        return

    result = classify(punches, staff_member)
    dirty_punches = []
    for punch, decision in zip(punches, result.decisions):
        punch_type = {ENTRY: AttendancePunch.ENTRY, EXIT: AttendancePunch.EXIT}.get(decision.label, AttendancePunch.UNKNOWN)
        note = decision.note[:200]
        if (punch.punch_type, punch.classification_note, punch.needs_review) != (punch_type, note, decision.needs_review):
            punch.punch_type, punch.classification_note, punch.needs_review = punch_type, note, decision.needs_review
            dirty_punches.append(punch)

    pairs_by_date = defaultdict(list)
    for pair in result.pairs:
        if pair["entry"] is not None:
            work_date = timezone.localdate(pair["entry"].punched_at)
        else:
            work_date = work_date_for_exit_without_entry(pair["exit"], staff_member)
        pairs_by_date[work_date].append(pair)

    if dirty_punches:
        AttendancePunch.objects.bulk_update(
            dirty_punches, ["punch_type", "classification_note", "needs_review"], batch_size=500
        )

    unknown_by_date = defaultdict(int)
    for punch in punches:
        if punch.punch_type == AttendancePunch.UNKNOWN:
            unknown_by_date[timezone.localdate(punch.punched_at)] += 1

    days_to_create = []
    for work_date, pairs in pairs_by_date.items():
        entries = [pair["entry"] for pair in pairs if pair["entry"]]
        exits = [pair["exit_at"] if pair.get("exit_at") else pair["exit"].punched_at for pair in pairs if pair.get("exit_at") or pair.get("exit")]
        entry_at = entries[0].punched_at if entries else None
        exit_at = exits[-1] if exits else None

        notes = []
        if len(pairs) > 1:
            notes.append("Hay más de un turno registrado este día.")
        if any(pair.get("entry") and is_weekend_24h_entry(pair["entry"].punched_at, staff_member) for pair in pairs):
            notes.append("Turno de fin de semana 24 hs.")
        if any(pair.get("estimated_exit") for pair in pairs):
            notes.append("Salida estimada automáticamente por falta de fichada.")
        if any(pair.get("delayed_exit") for pair in pairs):
            notes.append("Salida tomada de una fichada posterior fuera del horario normal.")
        if unknown_by_date.get(work_date):
            notes.append("Hay fichadas duplicadas o fuera de par.")
        day_punches = [punch for pair in pairs for punch in (pair["entry"], pair["exit"]) if punch]
        doubtful = any(punch.needs_review for punch in day_punches)
        if doubtful:
            notes.append("Hay fichadas dudosas para revisar.")
        if any(punch.classification_note.startswith("Se apretó") for punch in day_punches):
            notes.append("Se corrigió un botón mal apretado en el reloj.")
        if any(punch.manual_type for punch in day_punches):
            notes.append("Incluye correcciones manuales.")

        if staff_member is None:
            status = AttendanceDay.UNKNOWN_PERSON
            notes.append("ID no cargado en personal.")
        elif doubtful:
            status = AttendanceDay.REVIEW
        elif not entry_at and exit_at:
            status = AttendanceDay.MISSING_ENTRY
        elif entry_at and not exit_at:
            status = AttendanceDay.MISSING_EXIT
        elif entry_at and exit_at:
            status = AttendanceDay.REVIEW if len(pairs) > 1 or unknown_by_date.get(work_date) else AttendanceDay.COMPLETE
        else:
            status = AttendanceDay.REVIEW

        pair_imports = [
            punch.source_import
            for pair in pairs
            for punch in (pair["entry"], pair["exit"])
            if punch and punch.source_import_id
        ]
        latest_import = attendance_import
        if latest_import is None and pair_imports:
            latest_import = max(pair_imports, key=lambda item: item.uploaded_at)

        days_to_create.append(AttendanceDay(
            dni=dni,
            work_date=work_date,
            staff_member=staff_member,
            name_snapshot=staff_member.full_name.strip() if staff_member else "",
            entry_at=entry_at,
            exit_at=exit_at,
            status=status,
            notes=" ".join(notes),
            latest_import=latest_import,
        ))

    if days_to_create:
        AttendanceDay.objects.bulk_create(days_to_create, batch_size=500)


def parse_staff_lines(raw_bytes):
    text = decode_file_bytes(raw_bytes)
    rows = []
    skipped = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if ("dni" in line.lower() or "id" in line.lower()) and not re.search(r"\d", line):
            continue
        if looks_like_attendance_punch_line(line):
            skipped += 1
            continue

        parts = [part.strip() for part in re.split(r"[;,\t|]", line) if part.strip()]
        dni = ""
        document_number = ""
        name_parts = []
        for part in parts:
            possible_dni = normalize_dni(part)
            if possible_dni and 1 <= len(possible_dni) <= 12 and not looks_like_date_token(possible_dni):
                if not dni:
                    dni = possible_dni
                elif not document_number and 7 <= len(possible_dni) <= 9:
                    document_number = possible_dni
            else:
                name_parts.append(part)

        if dni and not document_number and 7 <= len(dni) <= 9:
            document_number = dni

        if dni and not name_parts:
            name_parts = [re.sub(r"\b\d{1,12}\b", "", line, count=1).strip(" ;-|,\t")]
            if document_number and document_number != dni:
                name_parts = [re.sub(re.escape(document_number), "", name_parts[0]).strip(" ;-|,\t")]

        if not dni:
            dni = parse_dni_from_line(line)
            if dni:
                if 7 <= len(dni) <= 9:
                    document_number = dni
                name_parts = [re.sub(re.escape(dni), "", line).strip(" ;-|,\t")]

        name = " ".join(part for part in name_parts if part).strip()
        if dni and name and looks_like_person_name(name):
            rows.append({"dni": dni, "full_name": name, "document_number": document_number})
        else:
            skipped += 1

    return rows, skipped

def import_staff_list(raw_bytes):
    rows, skipped = parse_staff_lines(raw_bytes)
    rows_by_dni = {row["dni"]: row for row in rows}
    created = 0
    updated = 0

    for row in rows_by_dni.values():
        defaults = {
            "full_name": row["full_name"],
            "active": True,
        }
        if row.get("document_number"):
            defaults["document_number"] = row["document_number"]
        member, was_created = StaffMember.objects.update_or_create(dni=row["dni"], defaults=defaults)
        if was_created:
            created += 1
        else:
            updated += 1
        attach_staff_member_to_attendance(member)

    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
    }


def attach_staff_member_to_attendance(member):
    AttendancePunch.objects.filter(dni=member.dni).update(staff_member=member)
    rebuild_attendance_days_for_dni(member.dni)


def remove_attendance_import(attendance_import):
    affected_dnis = set(attendance_import.punches.values_list("dni", flat=True))
    attendance_import.punches.update(source_import=None)

    if attendance_import.file:
        attendance_import.file.delete(save=False)
    attendance_import.delete()

    for dni in affected_dnis:
        rebuild_attendance_days_for_dni(dni)


def refresh_attendance_import_counts(import_ids):
    for attendance_import in AttendanceImport.objects.filter(pk__in=import_ids):
        attendance_import.imported_punches = attendance_import.punches.count()
        attendance_import.unknown_people = (
            attendance_import.punches.filter(staff_member__isnull=True)
            .values("dni")
            .distinct()
            .count()
        )
        attendance_import.save(update_fields=["imported_punches", "unknown_people"])


def remove_attendance_dni(dni):
    normalized_dni = normalize_dni(dni)
    if not normalized_dni:
        return {
            "dni": "",
            "staff_deleted": False,
            "punches_deleted": 0,
            "days_deleted": 0,
        }

    import_ids = set(
        AttendancePunch.objects.filter(dni=normalized_dni, source_import__isnull=False)
        .values_list("source_import_id", flat=True)
    )
    staff_deleted = StaffMember.objects.filter(dni=normalized_dni).delete()[0] > 0
    punches_deleted = AttendancePunch.objects.filter(dni=normalized_dni).delete()[0]
    days_deleted = AttendanceDay.objects.filter(dni=normalized_dni).delete()[0]
    refresh_attendance_import_counts(import_ids)

    return {
        "dni": normalized_dni,
        "staff_deleted": staff_deleted,
        "punches_deleted": punches_deleted,
        "days_deleted": days_deleted,
    }
