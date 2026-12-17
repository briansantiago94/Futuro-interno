"""Receptor exclusivo del agente MB360; no usa sesiones ni archivos locales."""
import hashlib
import json
import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .attendance_import import classify_punch, import_attendance_punches
from .punch_classifier import device_state_from_code
from .models import AttendanceImport, AttendancePunch, FichadorSync, StaffMember

MAX_BYTES = 100_000
ZONE = ZoneInfo('America/Argentina/Buenos_Aires')
# Ventana aceptada: nada anterior al historial posible del reloj ni posterior a "ahora".
EARLIEST_PUNCH = datetime(2015, 1, 1, tzinfo=ZONE)
FUTURE_TOLERANCE = timedelta(minutes=10)
# Intentos con token inválido por IP antes de responder 429 (sólo en la nube).
FAILED_AUTH_LIMIT = 20


def in_range(item, now=None):
    now = now or timezone.now()
    return EARLIEST_PUNCH <= item['punched_at'] <= now + FUTURE_TOLERANCE


def validate(payload):
    if not isinstance(payload, dict) or set(payload) != {'fichadas'}:
        raise ValueError
    records = payload['fichadas']
    if not isinstance(records, list) or not 1 <= len(records) <= 500:
        raise ValueError
    parsed = []
    for item in records:
        # 'estado' (botón del reloj) es opcional: los agentes anteriores no lo mandan.
        if not isinstance(item, dict) or set(item) not in ({'id', 'fecha_hora'}, {'id', 'fecha_hora', 'estado'}):
            raise ValueError
        uid, stamp, state = item['id'], item['fecha_hora'], item.get('estado')
        if 'estado' in item and (type(state) is not int or not 0 <= state <= 255):
            raise ValueError
        if not isinstance(uid, str) or not re.fullmatch(r'[0-9]{1,12}', uid):
            raise ValueError
        if not isinstance(stamp, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}', stamp):
            raise ValueError
        dt = datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S')
        parsed.append({'dni': uid, 'punched_at': timezone.make_aware(dt, ZONE),
                       'punch_type': classify_punch(dt.time()),
                       'device_state': device_state_from_code(state),
                       'line_number': len(parsed) + 1, 'raw_line': uid + ' ' + stamp})
    return parsed


def existing_keys(parsed):
    # Las borradas a mano cuentan como ya recibidas: la PC las confirma y no las reenvía.
    from .attendance_import import deleted_punch_keys
    return set(AttendancePunch.objects.filter(
        dni__in={item['dni'] for item in parsed},
        punched_at__in=[item['punched_at'] for item in parsed]
    ).values_list('dni', 'punched_at')) | deleted_punch_keys(parsed)


def check_existing(parsed):
    existing = existing_keys(parsed)
    now = timezone.now()
    # Fuera de rango cuenta como "existente": el agente lo confirma sin reenviarlo.
    found = [index for index, item in enumerate(parsed)
             if (item['dni'], item['punched_at']) in existing or not in_range(item, now)]
    found_set = set(found)
    return {'parsed': len(parsed), 'existing': found,
            'missing': [index for index in range(len(parsed)) if index not in found_set]}


@transaction.atomic
def receive(parsed, remote_ip=None):
    # One bounded status row also serializes API retries, including initial history.
    FichadorSync.objects.get_or_create(pk=1)
    state = FichadorSync.objects.select_for_update().get(pk=1)
    # Fechas imposibles (reloj desconfigurado o lote falsificado) se descartan, pero el lote
    # se confirma igual: si no, el agente reintentaría para siempre.
    now = timezone.now()
    out_of_range = [item for item in parsed if not in_range(item, now)]
    parsed = [item for item in parsed if in_range(item, now)]
    if not parsed:
        state.last_ip = remote_ip
        state.skipped_out_of_range += len(out_of_range)
        mark_alive(state, now)
        state.save(update_fields=['last_ip', 'skipped_out_of_range', 'last_heartbeat', 'alerts'])
        # Protocolo del agente: lo descartado se informa como ya confirmado ("duplicates");
        # un "skipped" distinto de cero haría que el agente reintente el lote indefinidamente.
        return {'parsed': len(out_of_range), 'imported': 0, 'duplicates': len(out_of_range), 'skipped': 0,
                'unknown_people': 0, 'out_of_range': len(out_of_range)}
    from .attendance_import import lock_attendance_ids
    lock_attendance_ids(item['dni'] for item in parsed)
    ids = {item['dni'] for item in parsed}
    existing = existing_keys(parsed)
    novel = []
    for item in parsed:
        key = item['dni'], item['punched_at']
        if key not in existing:
            novel.append(item)
            existing.add(key)
    known = set(StaffMember.objects.filter(dni__in=ids).values_list('dni', flat=True))
    result = {'parsed': len(parsed) + len(out_of_range), 'imported': 0, 'duplicates': len(parsed) + len(out_of_range),
              'skipped': 0, 'unknown_people': len(ids - known), 'out_of_range': len(out_of_range)}
    if novel:
        # One audit import per day with new data; duplicate-only retries add no rows.
        name = 'Fichador MB360 ' + timezone.localdate(timezone=ZONE).isoformat()
        batch = AttendanceImport.objects.filter(original_name=name, imported_by_name='Fichador MB360').first()
        if batch is None:
            batch = AttendanceImport.objects.create(original_name=name, imported_by_name='Fichador MB360',
                notes='Sincronización automática. Fichadas originales conservadas; sin archivo adjunto.')
        totals = batch.total_lines, batch.imported_punches, batch.duplicate_punches
        raw = ('\n'.join(item['raw_line'] for item in novel)).encode()
        imported = import_attendance_punches(batch, raw, parsed_punches=novel)
        result['imported'] = imported['imported']
        result['duplicates'] = len(parsed) + len(out_of_range) - result['imported']
        batch.total_lines += totals[0]
        batch.imported_punches += totals[1]
        batch.duplicate_punches += totals[2]
        batch.unknown_people = batch.punches.filter(staff_member__isnull=True).values('dni').distinct().count()
        batch.file_size += len(raw)
        prev = (batch.content_hash or '').encode()
        batch.content_hash = hashlib.sha256(prev + b'\n' + raw if prev else raw).hexdigest()
        batch.save()
    if novel and result['imported']:
        announce_punches(state, novel, now)
    mark_alive(state, now)
    state.last_success = timezone.now()
    state.last_punch = max(item['punched_at'] for item in parsed)
    state.parsed, state.imported, state.duplicates = result['parsed'], result['imported'], result['duplicates']
    state.total_imported += result['imported']
    state.skipped_out_of_range += len(out_of_range)
    state.last_ip = remote_ip
    state.save()
    return result


def mark_alive(state, now):
    """Cualquier contacto de la PC cuenta como señal de vida (sólo para agentes que mandan señal)."""
    if state.last_heartbeat is None:
        return
    state.last_heartbeat = now
    alerts = dict(state.alerts or {})
    if alerts.pop('silencio', None):
        from . import push
        push.fichador_notice('El fichador volvió a conectarse', 'La PC del reloj se comunica de nuevo con la web.')
    state.alerts = alerts


def announce_punches(state, novel, now):
    from . import push
    keys = {(item['dni'], item['punched_at']) for item in novel}
    punches = [punch for punch in AttendancePunch.objects.select_related('staff_member').filter(
        dni__in={dni for dni, _ in keys}, punched_at__in=[when for _, when in keys])
        if (punch.dni, punch.punched_at) in keys]
    push.punches_received(punches)
    # Fichadas de las últimas 48 h que llegan con más de media hora de demora: la PC estuvo sin enviar.
    recent = [punch.punched_at for punch in punches if punch.punched_at >= now - timedelta(hours=48)]
    oldest = min(recent) if recent else None
    alerts = dict(state.alerts or {})
    last_alert = alerts.get('atraso')
    quiet = last_alert and now - datetime.fromisoformat(last_alert) < timedelta(hours=2)
    if oldest and now - oldest > push.LATE_PUNCH and not quiet:
        alerts['atraso'] = now.isoformat()
        state.alerts = alerts
        late = sum(1 for when in recent if now - when > push.LATE_PUNCH)
        push.fichador_notice(
            'Llegaron fichadas con atraso',
            f'{late} fichada{"s" if late != 1 else ""} llegaron tarde; la más vieja es de las '
            f'{timezone.localtime(oldest).strftime("%d/%m %H:%M")}. La PC del reloj estuvo un rato sin enviar.')


@transaction.atomic
def heartbeat(payload):
    """Señal de la PC del reloj cada 5 minutos: indica que funciona aunque nadie fiche."""
    if not isinstance(payload, dict) or set(payload) != {'reloj_ok', 'pendientes'}:
        raise ValueError
    clock_ok, pending = payload['reloj_ok'], payload['pendientes']
    if type(clock_ok) is not bool or type(pending) is not int or not 0 <= pending <= 10_000_000:
        raise ValueError
    from . import push
    FichadorSync.objects.get_or_create(pk=1)
    state = FichadorSync.objects.select_for_update().get(pk=1)
    now = timezone.now()
    if state.last_heartbeat is None:
        state.last_heartbeat = now
    mark_alive(state, now)
    alerts = dict(state.alerts or {})
    if not clock_ok and not alerts.get('reloj'):
        alerts['reloj'] = now.isoformat()
        push.fichador_notice('La PC no puede leer el reloj',
                             'El fichador MB360 no responde en la red. Revisá que esté encendido y conectado.')
    elif clock_ok and alerts.pop('reloj', None):
        push.fichador_notice('El reloj volvió a responder', 'La PC vuelve a leer las fichadas del MB360.')
    state.alerts, state.clock_ok, state.pending_events = alerts, clock_ok, pending
    state.save(update_fields=['last_heartbeat', 'alerts', 'clock_ok', 'pending_events'])
    return {'ok': True}


def failed_auth_allowed(request):
    """Cuota de tokens inválidos por IP, compartida entre funciones serverless."""
    from django.conf import settings
    if not getattr(settings, 'CLOUD_MODE', False):
        return True
    from cloud.security import client_ip, consume_bucket
    return consume_bucket('fichador:' + client_ip(request), FAILED_AUTH_LIMIT)


def request_ip(request):
    from django.conf import settings
    if getattr(settings, 'CLOUD_MODE', False):
        from cloud.security import client_ip
        value = client_ip(request)
        return None if value == 'unknown' else value
    return request.META.get('REMOTE_ADDR') or None


@transaction.non_atomic_requests
@csrf_exempt
@require_POST
def recibir_fichadas(request):
    token = os.environ.get('FICHADOR_TOKEN', '')
    supplied = request.headers.get('Authorization', '')
    if token:
        authorized = len(token) >= 32 and constant_time_compare(supplied, 'Bearer ' + token)
    else:
        # Optional DB provisioning stores only the digest, never the bearer secret.
        digest = FichadorSync.objects.filter(pk=1).values_list('token_digest', flat=True).first()
        candidate = supplied[7:] if supplied.startswith('Bearer ') else ''
        authorized = bool(digest and len(candidate) >= 32 and constant_time_compare(
            hashlib.sha256(candidate.encode()).hexdigest(), digest))
    if not authorized:
        if not failed_auth_allowed(request):
            return JsonResponse({'error': 'Demasiados intentos'}, status=429)
        return JsonResponse({'error': 'No autorizado'}, status=401)
    if not request.is_secure():
        return JsonResponse({'error': 'Se requiere HTTPS'}, status=400)
    if request.content_type != 'application/json':
        return JsonResponse({'error': 'Se requiere application/json'}, status=415)
    try:
        size = int(request.META.get('CONTENT_LENGTH') or 0)
        if size > MAX_BYTES:
            return JsonResponse({'error': 'Lote demasiado grande'}, status=413)
        raw = request.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return JsonResponse({'error': 'Lote demasiado grande'}, status=413)
        data = json.loads(raw)
        if request.headers.get('X-Fichador-Latido') == '1':
            with timezone.override(ZONE):
                return JsonResponse(heartbeat(data))
        parsed = validate(data)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return JsonResponse({'error': 'Formato de fichadas inválido'}, status=400)
    except DatabaseError:
        return JsonResponse({'error': 'No se registró la señal; reintentar'}, status=503)
    try:
        with timezone.override(ZONE):
            if request.headers.get('X-Fichador-Check') == '1':
                return JsonResponse(check_existing(parsed))
            return JsonResponse(receive(parsed, request_ip(request)))
    except DatabaseError:
        # The atomic block has rolled back; client retains all pending events.
        return JsonResponse({'error': 'No se confirmó el lote; reintentar'}, status=503)
