"""Identidad conservadora: bytes y período del archivo; datos exactos de un viaje."""
import hashlib
import json
from pathlib import Path
from datetime import timezone
from decimal import Decimal
from django.conf import settings
from flota.models import SpreadsheetArchive, Movement


def archive_identity(file, month, year):
    digest = hashlib.sha256()
    for chunk in file.chunks():
        digest.update(chunk)
    file.seek(0)
    digest.update(json.dumps([month, year], separators=(',', ':')).encode())
    return digest.hexdigest()


def archive_already_exists(identity, size, month, year):
    if SpreadsheetArchive.objects.filter(content_fingerprint=identity).exists():
        return True
    # Compatibilidad: no leer adjuntos en migraciones ni borrar duplicados viejos.
    for old in SpreadsheetArchive.objects.filter(content_fingerprint__isnull=True,
            file_size=size, period_month=month, period_year=year).iterator():
        try:
            if not getattr(settings, 'CLOUD_MODE', False):
                path = Path(old.file.path).resolve()
                if not path.is_relative_to(Path(settings.MEDIA_ROOT).resolve()):
                    continue
            with old.file.open('rb') as file:
                if archive_identity(file, month, year) == identity:
                    return True
        except OSError:
            continue
    return False


def movement_identity(candidate):
    # Una hora inventada para una planilla diaria no identifica un viaje.
    if candidate.get('time_is_uncertain'):
        return None
    from flota.excel_import import split_remittances
    def number(value):
        return str(Decimal(str(value)).normalize()) if value is not None else None
    values = [candidate['vehicle'].pk, candidate['departure_at'].astimezone(timezone.utc).isoformat(), candidate['return_at'].astimezone(timezone.utc).isoformat(),
        (candidate.get('driver_name') or 'Sin chofer').strip().casefold(),
        candidate.get('destination', '').strip().casefold(),
        *[number(candidate.get(key)) for key in ('departure_km', 'return_km', 'distance_km')],
        sorted(split_remittances(candidate.get('remittance', '')))]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def imported_movement_exists(candidate, identity):
    if not identity:
        return False
    if Movement.objects.filter(import_fingerprint=identity).exists():
        return True
    for old in Movement.objects.filter(import_fingerprint__isnull=True, source_archive__isnull=False,
            time_is_uncertain=False, vehicle=candidate['vehicle'], departure_at=candidate['departure_at'],
            return_at=candidate['return_at']).select_related('vehicle').prefetch_related('remittances'):
        prior = dict(vehicle=old.vehicle, departure_at=old.departure_at, return_at=old.return_at,
            driver_name=old.driver_name, destination=old.destination, departure_km=old.departure_km,
            return_km=old.return_km, distance_km=old.distance_km,
            remittance=';'.join(item.number for item in old.remittances.all()))
        if movement_identity(prior) == identity:
            return True
    return False
