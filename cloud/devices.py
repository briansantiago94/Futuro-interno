"""Equipos de confianza: la PC de Garita entra sola como Garita, sin contraseña.

- Sólo un administrador verificado con Google lo habilita, desde ese mismo equipo.
- Sólo para usuarios comunes: nunca para administradores ni el propietario.
- «Cambiar usuario» en ese equipo pausa el ingreso automático hasta cerrar la app,
  para que otra persona pueda entrar; la pantalla de ingreso ofrece volver.
"""
import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from flota.access import current_app_user, login_app_user, logout_app_user
from flota.models import AppUser

from .models import AdminAudit, TrustedDevice

COOKIE = 'futuro_equipo'
PAUSE_COOKIE = 'futuro_equipo_pausa'
COOKIE_AGE = 400 * 24 * 3600  # el máximo que respetan los navegadores


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def can_be_trusted(user):
    return bool(user and user.active and user.requires_password and not user.must_change_password
                and not user.is_owner and not user.can_manage_all
                and 'users.manage' not in (user.permissions or []))


def trusted_device(request):
    token = request.COOKIES.get(COOKIE, '')
    if not token or len(token) > 100:
        return None
    device = (TrustedDevice.objects.select_related('user')
              .filter(token_hash=_hash(token), revoked_at__isnull=True).first())
    if not device or not can_be_trusted(device.user):
        return None
    return device


def login_with_device(request, force=False):
    """Inicia sesión con el equipo de confianza; None si no hay o está en pausa."""
    if request.COOKIES.get(PAUSE_COOKIE) and not force:
        return None
    device = trusted_device(request)
    if not device:
        return None
    login_app_user(request, device.user)
    now = timezone.now()
    if not device.last_used_at or now - device.last_used_at > timedelta(hours=1):
        TrustedDevice.objects.filter(pk=device.pk).update(last_used_at=now)
    return device.user


def _verified_admin(request):
    from cloud.views import can_manage
    from .security import active_grant
    if not can_manage(request):
        return None
    return active_grant(request, '/api/admin/users')


@require_POST
def trust_device(request, pk):
    grant = _verified_admin(request)
    target = get_object_or_404(AppUser, pk=pk)
    if not grant:
        messages.error(request, 'Verificá tu identidad con Google antes de confiar en un equipo.')
        return redirect('user_edit', pk=pk)
    if not can_be_trusted(target):
        messages.error(request, 'Sólo se puede confiar un equipo a un usuario común activo, no a un administrador.')
        return redirect('user_edit', pk=pk)
    name = (request.POST.get('name') or '').strip()[:80] or 'Equipo de confianza'
    token = secrets.token_urlsafe(32)
    TrustedDevice.objects.create(user=target, name=name, token_hash=_hash(token), created_by=request.app_user)
    AdminAudit.objects.create(actor=request.app_user, target_id=target.pk,
                              action=f'equipo de confianza: {name}', google_subject=grant.google_subject)
    # El administrador sale y este equipo queda adentro como el usuario elegido.
    logout_app_user(request)
    login_app_user(request, target)
    messages.success(request, f'Este equipo entra solo como {target.name}.')
    response = redirect('/')
    response.set_cookie(COOKIE, token, max_age=COOKIE_AGE, httponly=True, samesite='Lax',
                        secure=getattr(settings, 'SESSION_COOKIE_SECURE', False))
    response.delete_cookie(PAUSE_COOKIE)
    return response


@require_POST
def revoke_device(request, pk, device_pk):
    grant = _verified_admin(request)
    if not grant:
        messages.error(request, 'Verificá tu identidad con Google antes de quitar un equipo.')
        return redirect('user_edit', pk=pk)
    device = get_object_or_404(TrustedDevice, pk=device_pk, user_id=pk, revoked_at__isnull=True)
    device.revoked_at = timezone.now()
    device.save(update_fields=['revoked_at'])
    AdminAudit.objects.create(actor=request.app_user, target_id=pk,
                              action=f'equipo quitado: {device.name}', google_subject=grant.google_subject)
    messages.success(request, f'«{device.name}» ya no entra solo como {device.user.name}.')
    return redirect('user_list')


@require_POST
def device_login(request):
    """Botón de la pantalla de ingreso: vuelve al usuario del equipo de confianza."""
    user = login_with_device(request, force=True)
    response = redirect('/' if user else 'login')
    response.delete_cookie(PAUSE_COOKIE)
    return response
