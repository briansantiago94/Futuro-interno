import re
import unicodedata
import zipfile
from datetime import datetime, time, timedelta
from difflib import SequenceMatcher
from pathlib import PurePosixPath
from xml.etree import ElementTree

from django.db import IntegrityError, transaction
from .services.upload_safety import read_xml, column_index as safe_column_index, MAX_ROWS, MAX_CELLS
from django.utils import timezone

from .models import Movement, MovementRemittance, SpreadsheetArchive, Vehicle, VehicleAlias


HEADER_ALIASES = {
    "salida": "departure_time",
    "entrada": "return_time",
    "nombre": "driver_name",
    "vehiculo": "vehicle_text",
    "remito": "remittance",
    "kmsalida": "departure_km",
    "kmentrada": "return_km",
    "obra": "destination",
    "destino": "destination",
    "obramochilabaul": "destination",
    "observacion": "notes",
    "observaciones": "notes",
    "acompanante": "companion",
    "kmtotal": "distance_km",
}

KNOWN_DESTINATION_KEYWORDS = {
    "obras",
    "obra",
    "alberdi",
    "canning",
    "condo4",
    "condo5",
    "ezeiza",
    "gomeria",
    "compras",
    "sanvicente",
    "piguernica",
    "guernica",
    "condo",
    "barrio",
    "principado",
    "galpon",
    "fincas",
    "ypf",
    "pozo",
    "fanelli",
    "burzaco",
    "canuelas",
    "bellavista",
    "montegrande",
    "longchamp",
    "caba",
    "hipico",
    "viacargo",
    "ferreteria",
    "castex",
    "catriel",
    "claromeco",
    "lauquen",
    "nogadys",
    "caballeriza",
    "sumideros",
    "taller",
    "herreria",
    "capfederal",
    "alquilatodo",
    "alquilotodo",
    "quilmes",
    "carniceria",
    "saintthomas",
    "jonte",
    "ceramicas",
    "laplata",
    "lavallol",
    "puente2",
    "hurllingam",
    "hurlingham",
    "sanpedro",
    "avellaneda",
    "segurola",
    "lubricentro",
    "casanova",
    "zonaoeste",
    "hierros",
    "casaderudi",
    "camara",
    "buscatosca",
    "buscartosca",
    "tirarbasura",
    "limpiezabanos",
    "limpiezadebanos",
    "retira",
    "retiro",
    "lleva",
    "inspeccion",
    "almuerzo",
    "helicopterohormigon",
}

CANONICAL_DESTINATIONS = {
    "obra": "Obras",
    "obras": "Obras",
    "alberdi": "Alberdi",
    "canning": "Canning",
    "condo4": "Condo 4",
    "condo5": "Condo 5",
    "ezeiza": "Ezeiza",
    "gomeria": "Gomeria",
    "compras": "Compras",
    "sanvicente": "San Vicente",
    "piguernica": "P.I Guernica",
    "guernica": "Guernica",
    "condo": "Condo",
    "condov": "Condo 5",
    "barrio": "Barrio",
    "principado": "Principado",
    "fincas": "Fincas",
    "ypf": "YPF",
    "pozo": "Pozo",
    "fanelli": "Fanelli",
    "burzaco": "Burzaco",
    "canuelas": "Cañuelas",
    "bellavista": "Bella Vista",
    "montegrande": "Monte Grande",
    "longchamp": "Longchamp",
    "caba": "CABA",
    "hipico": "Hipico",
    "viacargo": "Via Cargo",
    "ferreteria": "Ferreteria",
    "castex": "Castex",
    "catriel": "Catriel",
    "claromeco": "Claromeco",
    "lauquen": "Lauquen",
    "nogadys": "Nogadys",
    "caballeriza": "Caballeriza",
    "sumideros": "Sumideros",
    "herreria": "Herreria",
    "capfederal": "Cap Federal",
    "alquilatodo": "Alquilatodo",
    "alquilotodo": "Alquilo todo",
    "quilmes": "Quilmes",
    "carniceria": "Carniceria",
    "saintthomas": "Saint Thomas",
    "jonte": "Jonte",
    "ceramicas": "Ceramicas",
    "laplata": "La Plata",
    "lavallol": "Lavallol",
    "puente2": "Puente 2",
    "hurllingam": "Hurlingham",
    "hurlingham": "Hurlingham",
    "sanpedro": "San Pedro",
    "avellaneda": "Avellaneda",
    "segurola": "Segurola",
    "lubricentro": "Lubricentro",
    "casanova": "Casanova",
    "zonaoeste": "Zona Oeste",
    "hierros": "Hierros",
    "casaderudi": "Casa de Rudi",
}


def normalize_text(value):
    value = str(value or "").strip().lower()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    return "".join(char for char in value if char.isalnum())


def parse_all_archives():
    aliases = build_alias_index()
    archives = list(SpreadsheetArchive.objects.all().order_by("period_year", "period_month", "id"))
    imported_keys = set(
        Movement.objects.filter(source_archive_id__in=[archive.pk for archive in archives])
        .exclude(source_archive_id__isnull=True)
        .values_list("source_archive_id", "source_sheet", "source_row")
    )
    candidates = []
    for archive in archives:
        candidates.extend(parse_archive(archive, aliases, imported_keys))
    return candidates


def build_alias_index():
    alias_index = {}
    for alias in VehicleAlias.objects.filter(active=True).select_related("vehicle"):
        normalized = normalize_text(alias.alias)
        if normalized:
            alias_index[normalized] = alias.vehicle

    for vehicle in Vehicle.objects.all():
        for value in [vehicle.name, vehicle.identifier]:
            normalized = normalize_text(value)
            if normalized:
                alias_index.setdefault(normalized, vehicle)
    return alias_index


def parse_archive(archive, aliases=None, imported_keys=None):
    aliases = aliases or build_alias_index()
    if archive.extension.lower() != ".xlsx" or not archive.period_month or not archive.period_year:
        return []

    if imported_keys is None:
        imported_keys = set(
            Movement.objects.filter(source_archive=archive).values_list(
                "source_archive_id", "source_sheet", "source_row"
            )
        )

    try:
        with zipfile.ZipFile(archive.file.path) as workbook:
            shared_strings = read_shared_strings(workbook)
            rows = []
            for sheet_name, sheet_path in workbook_sheets(workbook):
                rows.extend(
                    parse_sheet(
                        workbook,
                        archive,
                        sheet_name,
                        sheet_path,
                        shared_strings,
                        aliases,
                        imported_keys,
                    )
                )
            return rows
    except (OSError, zipfile.BadZipFile, KeyError, ValueError, ElementTree.ParseError):
        return []


def parse_sheet(workbook, archive, sheet_name, sheet_path, shared_strings, aliases, imported_keys):
    if sheet_path not in workbook.namelist():
        return []

    day = day_from_sheet_name(sheet_name)
    if not day:
        return []

    root = read_xml(workbook, sheet_path)
    raw_rows = list(read_rows(root, shared_strings))
    header_index = find_header_index(raw_rows)
    if header_index is None:
        return []

    headers = header_map(raw_rows[header_index]["values"])
    candidates = []
    for row in raw_rows[header_index + 1 :]:
        candidate = row_to_candidate(
            archive,
            sheet_name,
            row,
            headers,
            day,
            aliases,
            imported_keys,
        )
        if candidate:
            candidates.append(candidate)
    return candidates


def read_shared_strings(workbook):
    if "xl/sharedStrings.xml" not in workbook.namelist():
        return []
    root = read_xml(workbook, "xl/sharedStrings.xml")
    values = []
    for string_item in root.findall("{*}si"):
        texts = [node.text or "" for node in string_item.findall(".//{*}t")]
        values.append("".join(texts))
    return values


def workbook_sheets(workbook):
    workbook_xml = read_xml(workbook, "xl/workbook.xml")
    rels_xml = read_xml(workbook, "xl/_rels/workbook.xml.rels")
    rels = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels_xml.findall("{*}Relationship")}
    sheets = []
    for sheet in workbook_xml.findall(".//{*}sheet"):
        relationship_id = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        target = rels.get(relationship_id, "worksheets/sheet1.xml")
        path = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("xl") / target)
        sheets.append((sheet.attrib.get("name", ""), path))
    return sheets


def read_rows(root, shared_strings):
    total_cells = 0
    for row_number, row_node in enumerate(root.findall(".//{*}sheetData/{*}row"), 1):
        if row_number > MAX_ROWS:
            raise ValueError('Demasiadas filas en la planilla.')
        values = []
        for cell in row_node.findall("{*}c"):
            index = column_index(cell.attrib.get("r", "A"))
            while len(values) <= index:
                values.append("")
            values[index] = cell_value(cell, shared_strings)
        total_cells += len(values)
        if total_cells > MAX_CELLS:
            raise ValueError('Demasiadas celdas en la planilla.')
        yield {"number": int(row_node.attrib.get("r", "0") or 0), "values": values}


def column_index(cell_reference):
    return safe_column_index(cell_reference)


def cell_value(cell, shared_strings):
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//{*}t"))

    value_node = cell.find("{*}v")
    if value_node is None or value_node.text is None:
        return ""

    value = value_node.text
    if cell_type == "s":
        try:
            return shared_strings[int(value)]
        except (ValueError, IndexError):
            return value
    return value


def day_from_sheet_name(sheet_name):
    match = re.search(r"\d+", str(sheet_name or ""))
    if not match:
        return None
    day = int(match.group(0))
    if 1 <= day <= 31:
        return day
    return None


def find_header_index(rows):
    for index, row in enumerate(rows[:8]):
        normalized_values = [normalize_text(value) for value in row["values"]]
        if "salida" in normalized_values and "entrada" in normalized_values and "vehiculo" in normalized_values:
            return index
    return None


def header_map(header_values):
    mapping = {}
    for index, value in enumerate(header_values):
        key = HEADER_ALIASES.get(normalize_text(value))
        if key:
            mapping[key] = index
    return mapping


def get_value(values, headers, key):
    index = headers.get(key)
    if index is None or index >= len(values):
        return ""
    return values[index]


def row_to_candidate(archive, sheet_name, row, headers, day, aliases, imported_keys):
    values = row["values"]
    raw_vehicle = clean_display(get_value(values, headers, "vehicle_text"))
    if not raw_vehicle:
        return None

    departure_time = parse_time_value(get_value(values, headers, "departure_time"))
    return_time = parse_time_value(get_value(values, headers, "return_time"))
    driver_name = clean_display(get_value(values, headers, "driver_name"))
    remittance = clean_display(get_value(values, headers, "remittance"))
    destination = clean_display(get_value(values, headers, "destination"))
    notes = clean_display(get_value(values, headers, "notes"))
    destination, notes = move_observation_destination(destination, notes)
    companion = clean_display(get_value(values, headers, "companion"))
    departure_km = parse_int(get_value(values, headers, "departure_km"))
    return_km = parse_int(get_value(values, headers, "return_km"))
    raw_distance_km = parse_int(get_value(values, headers, "distance_km"))
    vehicle, score, match_kind = match_vehicle(raw_vehicle, aliases)
    distance_is_estimated = bool(vehicle and vehicle.uses_estimated_distance)
    if distance_is_estimated:
        distance_km = first_clean_distance(raw_distance_km, return_km, departure_km)
        departure_km = None
        return_km = distance_km
    else:
        distance_km = clean_distance(raw_distance_km)
    already_imported = (archive.pk, str(sheet_name), row["number"]) in imported_keys

    time_is_uncertain = departure_time is None or return_time is None
    if time_is_uncertain:
        departure_at, return_at = day_usage_datetimes(archive.period_year, archive.period_month, day)
    else:
        departure_at = combine_datetime(archive.period_year, archive.period_month, day, departure_time)
        return_at = adjust_return_datetime(
            departure_at,
            combine_datetime(archive.period_year, archive.period_month, day, return_time),
        )
    reason = ""
    status = "safe"

    if already_imported:
        status = "imported"
        reason = "Ya importado"
    elif not vehicle:
        status = "ignored"
        reason = "Vehiculo externo o sin coincidencia"
    elif not departure_at or not return_at:
        status = "review"
        reason = "Fecha invalida en la planilla"
    elif not distance_is_estimated and departure_km is not None and return_km is not None and return_km < departure_km:
        status = "review"
        reason = "KM de entrada menor al KM de salida"
    elif match_kind != "alias":
        status = "review"
        reason = "Coincidencia dudosa"

    return {
        "key": f"{archive.pk}:{sheet_name}:{row['number']}",
        "archive": archive,
        "archive_id": archive.pk,
        "archive_name": archive.original_name,
        "sheet_name": str(sheet_name),
        "row_number": row["number"],
        "day": day,
        "driver_name": driver_name,
        "raw_vehicle": raw_vehicle,
        "vehicle": vehicle,
        "vehicle_id": vehicle.pk if vehicle else None,
        "vehicle_label": vehicle.display_name if vehicle else "",
        "score": score,
        "match_kind": match_kind,
        "status": status,
        "reason": reason,
        "departure_at": departure_at,
        "return_at": return_at,
        "time_is_uncertain": time_is_uncertain,
        "departure_label": format_dt(departure_at, time_is_uncertain),
        "return_label": "Uso del dia, sin horario" if time_is_uncertain else format_dt(return_at),
        "departure_km": departure_km,
        "return_km": return_km,
        "distance_km": clean_distance(distance_km),
        "distance_is_estimated": distance_is_estimated,
        "remittance": remittance,
        "destination": destination,
        "notes": notes,
        "companion": companion,
    }


def clean_display(value):
    return str(value or "").strip()


def move_observation_destination(destination, notes):
    destination = clean_display(destination)
    notes = clean_display(notes)
    if destination or not notes:
        return destination, notes

    lines = [line.strip() for line in notes.splitlines() if line.strip()]
    if not lines:
        return destination, ""

    extracted = destination_from_observation(lines[0])
    if not extracted:
        return destination, notes

    return extracted, "\n".join(lines[1:])


def destination_from_observation(value):
    text = clean_display(value)
    if not text or len(text) > 160:
        return ""

    labeled_match = re.match(r"^(obra|destino)\s*[:=\-]\s*(.+)$", text, flags=re.IGNORECASE)
    if labeled_match:
        return clean_display(labeled_match.group(2))[:160]

    normalized = normalize_text(text)
    if normalized.startswith("destino") and normalized not in {"destino", "destinos"}:
        cleaned = re.sub(r"^destino\s+", "", text, flags=re.IGNORECASE).strip()
        return (cleaned or text)[:160]
    if any(keyword in normalized for keyword in KNOWN_DESTINATION_KEYWORDS):
        return CANONICAL_DESTINATIONS.get(normalized, text[:160])
    if re.match(r"^[FL]\d+[FL]\d+", text, flags=re.IGNORECASE):
        return text[:160]
    if re.search(r"\bS\.?\s*V\.?\b", text, flags=re.IGNORECASE):
        return text[:160]
    return ""


def parse_time_value(value):
    value = clean_display(value)
    if not value:
        return None
    normalized = value.replace(",", ".")
    try:
        number = float(normalized)
    except ValueError:
        number = None

    if number is not None:
        fraction = number % 1
        seconds = int(round(fraction * 24 * 60 * 60))
        seconds = seconds % (24 * 60 * 60)
        return (datetime.min + timedelta(seconds=seconds)).time()

    match = re.search(r"(\d{1,2})\s*[:.]\s*(\d{2})", value)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return time(hour, minute)
    return None


def combine_datetime(year, month, day, time_value):
    if not time_value:
        return None
    try:
        naive = datetime(year, month, day, time_value.hour, time_value.minute, time_value.second)
    except ValueError:
        return None
    return timezone.make_aware(naive, timezone.get_current_timezone())


def day_usage_datetimes(year, month, day):
    try:
        start = timezone.make_aware(datetime(year, month, day, 0, 0), timezone.get_current_timezone())
        end = timezone.make_aware(datetime(year, month, day, 23, 59), timezone.get_current_timezone())
    except ValueError:
        return None, None
    return start, end


def adjust_return_datetime(departure_at, return_at):
    if departure_at and return_at and return_at < departure_at:
        return return_at + timedelta(days=1)
    return return_at


def parse_int(value):
    value = clean_display(value)
    if not value:
        return None
    value = value.replace(",", ".")
    try:
        return int(round(float(value)))
    except ValueError:
        return None


def clean_distance(value):
    if value is None:
        return None
    if 0 <= value <= 2000:
        return value
    return None


def first_clean_distance(*values):
    for value in values:
        distance = clean_distance(value)
        if distance is not None:
            return distance
    return None


def match_vehicle(raw_vehicle, aliases):
    normalized = normalize_text(raw_vehicle)
    if not normalized:
        return None, 0, "none"

    if normalized in aliases:
        return aliases[normalized], 100, "alias"

    best_vehicle = None
    best_score = 0
    for alias, vehicle in aliases.items():
        score = SequenceMatcher(None, normalized, alias).ratio()
        if score > best_score:
            best_score = score
            best_vehicle = vehicle

    if best_score >= 0.68:
        return best_vehicle, round(best_score * 100), "fuzzy"
    return None, round(best_score * 100), "none"


def format_dt(value, date_only=False):
    if not value:
        return "-"
    if date_only:
        return timezone.localtime(value).strftime("%d/%m/%Y")
    return timezone.localtime(value).strftime("%d/%m/%Y %H:%M")


def candidate_summary(candidates):
    return {
        "safe": sum(1 for candidate in candidates if candidate["status"] == "safe"),
        "review": sum(1 for candidate in candidates if candidate["status"] == "review"),
        "ignored": sum(1 for candidate in candidates if candidate["status"] == "ignored"),
        "imported": sum(1 for candidate in candidates if candidate["status"] == "imported"),
    }


def ignored_vehicle_summary(candidates):
    counts = {}
    for candidate in candidates:
        if candidate["status"] != "ignored":
            continue
        raw_vehicle = candidate["raw_vehicle"]
        counts[raw_vehicle] = counts.get(raw_vehicle, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:40]


def import_safe_candidates(candidates):
    return import_candidates([candidate for candidate in candidates if candidate["status"] == "safe"])


def import_manual_candidates(candidates, selected_vehicle_by_key):
    vehicle_ids = {vehicle_id for vehicle_id in selected_vehicle_by_key.values() if vehicle_id}
    vehicles = {vehicle.pk: vehicle for vehicle in Vehicle.objects.filter(pk__in=vehicle_ids)}
    to_import = []
    for candidate in candidates:
        vehicle_id = selected_vehicle_by_key.get(candidate["key"])
        if not vehicle_id:
            continue
        try:
            vehicle = vehicles.get(int(vehicle_id))
        except (TypeError, ValueError):
            continue
        if not vehicle:
            continue
        if not candidate["departure_at"] or not candidate["return_at"]:
            continue
        candidate = {**candidate, "vehicle": vehicle, "vehicle_id": vehicle.pk, "vehicle_label": vehicle.display_name}
        to_import.append(candidate)
    return import_candidates(to_import, match_status="manual")


def import_candidates(candidates, match_status=None):
    from .services.import_identity import movement_identity, imported_movement_exists
    created = 0
    skipped = 0
    for candidate in candidates:
        if not candidate.get("departure_at") or not candidate.get("return_at"):
            skipped += 1
            continue
        if Movement.objects.filter(
            source_archive_id=candidate["archive_id"],
            source_sheet=candidate["sheet_name"],
            source_row=candidate["row_number"],
        ).exists():
            skipped += 1
            continue

        candidate = normalize_candidate_for_import(candidate)
        identity = movement_identity(candidate)
        if imported_movement_exists(candidate, identity):
            skipped += 1
            continue
        try:
            with transaction.atomic():
                movement = Movement.objects.create(
                    import_fingerprint=identity,
                    vehicle=candidate["vehicle"],
                    driver_name=candidate["driver_name"] or "Sin chofer",
                    destination=candidate.get("destination", ""),
                    departure_at=candidate["departure_at"],
                    return_at=candidate["return_at"],
                    time_is_uncertain=candidate.get("time_is_uncertain", False),
                    departure_km=candidate["departure_km"],
                    return_km=candidate["return_km"],
                    distance_km=candidate["distance_km"],
                    distance_is_estimated=candidate.get("distance_is_estimated", False),
                    notes=build_notes(candidate),
                    source_archive_id=candidate["archive_id"],
                    source_sheet=candidate["sheet_name"],
                    source_row=candidate["row_number"],
                    source_vehicle_text=candidate["raw_vehicle"],
                    source_match_status=match_status or candidate["match_kind"],
                )

                for number in split_remittances(candidate["remittance"]):
                    MovementRemittance.objects.get_or_create(movement=movement, number=number)
        except IntegrityError:
            skipped += 1
            continue
        created += 1
    return {"created": created, "skipped": skipped}


def normalize_candidate_for_import(candidate):
    if (
        not candidate.get("distance_is_estimated")
        and candidate.get("departure_km") is not None
        and candidate.get("return_km") is not None
        and candidate["return_km"] < candidate["departure_km"]
    ):
        return {
            **candidate,
            "departure_km": None,
            "return_km": None,
            "distance_km": None,
            "km_import_note": (
                "KM no importados por inconsistencia en Excel: "
                f"salida {candidate['departure_km']} / entrada {candidate['return_km']}."
            ),
        }
    return candidate


def split_remittances(value):
    value = clean_display(value)
    if not value:
        return []
    numbers = []
    seen = set()
    for part in re.split(r"[,+;\n]", value):
        number = part.strip().upper()
        if number and number not in seen:
            numbers.append(number)
            seen.add(number)
    return numbers


def build_notes(candidate):
    parts = []
    if candidate["notes"]:
        parts.append(candidate["notes"])
    if candidate["companion"]:
        parts.append(f"Acompañante: {candidate['companion']}")
    if candidate.get("time_is_uncertain"):
        parts.append("Horario sin certeza: se registro como uso del dia de la planilla.")
    if candidate.get("km_import_note"):
        parts.append(candidate["km_import_note"])
    parts.append(
        "Importado desde "
        f"{candidate['archive_name']} - hoja {candidate['sheet_name']}, fila {candidate['row_number']}. "
        f"Vehiculo en Excel: {candidate['raw_vehicle']}."
    )
    return "\n".join(parts)
