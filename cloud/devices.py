"""Equipos: registro de dónde se abrió la web y equipos de confianza (entran solos).

Cómo se reconoce un equipo:
- Una llave aleatoria de 256 bits en una cookie protegida (HttpOnly, 400 días). En la base
  sólo queda su huella SHA-256.
- En la app de escritorio, además, el número de equipo de la PC (MachineGuid en Windows),
  que la app manda ya cifrado en el encabezado X-Futuro-Equipo; acá se guarda otra huella.
  Un equipo de confianza con número de equipo sólo entra si llegan la llave Y ese número:
  copiar la cookie a otra PC no alcanza.

Reglas:
- Sólo un administrador verificado con Google marca equipos de confianza, desde cualquier
  equipo, eligiéndolos de la lista.
- Sólo para usuarios comunes y activos: nunca administradores ni el propietario.
- «Cambiar usuario» en un equipo de confianza pausa el ingreso automático hasta cerrar la
  app; la pantalla de ingreso ofrece volver.
"""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from flota.access import login_app_user
from flota.models import AppUser

from .models import AdminAudit, Device

COOKIE = 'futuro_equipo'
PAUSE_COOKIE = 'futuro_equipo_pausa'
COOKIE_AGE = 400 * 24 * 3600  # el máximo que respetan los navegadores
HWID_HEADER = 'HTTP_X_FUTURO_EQUIPO'
FP_COOKIE = 'futuro_huella'
HWID_RE = re.compile(r'^[0-9a-f]{64}$')
TOUCH_EVERY = timedelta(minutes=10)


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def can_be_trusted(user):
    return bool(user and user.active and user.requires_password and not user.must_change_password
                and not user.is_owner and not user.can_manage_all
                and 'users.manage' not in (user.permissions or []))


def device_token(request):
    """Llave del equipo: la de la cookie o una nueva, que se guarda al responder."""
    token = getattr(request, '_device_token', None)
    if token:
        return token
    token = request.COOKIES.get(COOKIE, '')
    if not token or len(token) > 100:
        token = secrets.token_urlsafe(32)
        request._device_token_new = True
    request._device_token = token
    return token


def hwid_hash(request):
    value = request.META.get(HWID_HEADER, '').strip().lower()
    return _hash(value) if HWID_RE.match(value) else ''


def fp_hash(value):
    value = (value or '').strip().lower()
    return _hash(value) if HWID_RE.match(value) else ''


def _platform(request):
    agent = request.META.get('HTTP_USER_AGENT', '')
    for needle, label in (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Android'), ('Windows', 'Windows'),
                          ('Mac OS', 'Mac'), ('Linux', 'Linux')):
        if needle in agent:
            return label
    return 'Otro'


def current_device(request):
    if not request.COOKIES.get(COOKIE):
        return None
    if not hasattr(request, '_device_record'):
        request._device_record = Device.objects.select_related('trusted_user').filter(
            token_hash=_hash(device_token(request))).first()
    return request._device_record


def touch(request, user):
    """Anota (o actualiza) el equipo con el usuario que lo está usando."""
    now = timezone.now()
    hwid = hwid_hash(request)
    device = current_device(request) if request.COOKIES.get(COOKIE) else None
    fp = fp_hash(request.COOKIES.get(FP_COOKIE))
    if device is None:
        device, _ = Device.objects.get_or_create(token_hash=_hash(device_token(request)), defaults={
            'hwid_hash': hwid, 'fp_hash': fp, 'kind': Device.KIND_APP if hwid else Device.KIND_BROWSER,
            'platform': _platform(request), 'last_user': user})
        request._device_record = device
        return device
    changes = {}
    if hwid and not device.hwid_hash:
        changes.update(hwid_hash=hwid, kind=Device.KIND_APP)
    if fp and not device.fp_hash:
        changes.update(fp_hash=fp)
    if device.last_user_id != user.pk or now - device.last_seen > TOUCH_EVERY or changes:
        changes.update(last_user=user, last_seen=now)
        Device.objects.filter(pk=device.pk).update(**changes)
    return device


def trusted_device(request):
    """Equipo de confianza según la llave (todavía sin comprobar el hardware)."""
    if not request.COOKIES.get(COOKIE):
        return None
    device = current_device(request)
    if not device or not device.bound or not can_be_trusted(device.trusted_user):
        return None
    return device


def trusted_user(request, live_fp=''):
    """Usuario de confianza si coinciden la llave Y el hardware.

    App de escritorio: el número de equipo que manda la app. Navegador: la huella calculada en
    el momento por la pantalla de ingreso (nunca la de una cookie, que se podría copiar)."""
    device = trusted_device(request)
    if not device:
        return None
    if device.hwid_hash:
        ok = hmac.compare_digest(device.hwid_hash, hwid_hash(request))
    else:
        ok = bool(live_fp) and hmac.compare_digest(device.fp_hash, fp_hash(live_fp))
    return device.trusted_user if ok else None


def login_with_device(request, force=False, live_fp=''):
    if request.COOKIES.get(PAUSE_COOKIE) and not force:
        return None
    user = trusted_user(request, live_fp)
    if not user:
        return None
    login_app_user(request, user)
    return user


def set_device_cookie(request, response):
    if getattr(request, '_device_token_new', False):
        response.set_cookie(COOKIE, request._device_token, max_age=COOKIE_AGE, httponly=True, samesite='Lax',
                            secure=getattr(settings, 'SESSION_COOKIE_SECURE', False))
    return response


def device_choices(target):
    """Equipos para elegir: los usados en los últimos 90 días o ya de confianza de este usuario."""
    recent = timezone.now() - timedelta(days=90)
    return (Device.objects.select_related('last_user', 'trusted_user')
            .filter(last_seen__gte=recent) | Device.objects.filter(trusted_user=target)).distinct()[:100]


@require_POST
@transaction.atomic
def save_trusted_devices(request, pk):
    from cloud.views import can_manage
    from .security import active_grant
    target = get_object_or_404(AppUser, pk=pk)
    grant = active_grant(request, '/api/admin/users') if can_manage(request) else None
    if not grant:
        messages.error(request, 'Verificá tu identidad con Google antes de cambiar los equipos de confianza.')
        return redirect('user_edit', pk=pk)
    if not can_be_trusted(target):
        messages.error(request, 'Sólo un usuario común activo puede tener equipos de confianza.')
        return redirect('user_edit', pk=pk)
    chosen = {int(x) for x in request.POST.getlist('devices') if str(x).isdigit()}
    now = timezone.now()
    # Sólo equipos atados al hardware (número de equipo de la app o huella del navegador).
    added = (Device.objects.select_for_update().filter(pk__in=chosen, trusted_user__isnull=True)
             .exclude(hwid_hash='', fp_hash=''))
    added_codes = [d.code for d in added]
    added.update(trusted_user=target, trusted_at=now, trusted_by=request.app_user)
    removed = Device.objects.select_for_update().filter(trusted_user=target).exclude(pk__in=chosen)
    removed_codes = [d.code for d in removed]
    removed.update(trusted_user=None, trusted_at=None, trusted_by=None)
    if added_codes or removed_codes:
        detail = '; '.join(filter(None, [
            f"confía: {', '.join(added_codes)}" if added_codes else '',
            f"quita: {', '.join(removed_codes)}" if removed_codes else '']))
        AdminAudit.objects.create(actor=request.app_user, target_id=target.pk,
                                  action=f'equipos de confianza ({detail})'[:160], google_subject=grant.google_subject)
    messages.success(request, f'Equipos de confianza de {target.name} actualizados.')
    return redirect('user_list')


@require_POST
def device_login(request):
    """Ingreso del equipo de confianza: automático (navegador) o con el botón de la pantalla."""
    user = login_with_device(request, force=True, live_fp=request.POST.get('huella', ''))
    response = redirect('/' if user else '/ingresar/?equipo=no')
    if user:
        response.delete_cookie(PAUSE_COOKIE)
    return response
