from datetime import timedelta
from urllib.parse import urlsplit
from django.db import transaction
from django.urls import resolve, Resolver404
from django.utils import timezone
from django.utils.crypto import salted_hmac
from flota.access import session_fingerprint
from .models import LoginBucket, AdminGrant
import os
from ipaddress import ip_address

# Ventana corta: una verificación de Google habilita cambios sensibles durante 15 minutos.
ADMIN_VERIFICATION_TTL = timedelta(minutes=15)
# Destinos permitidos después de verificar con Google.
VERIFIED_NEXT_PATHS = {'/usuarios/', '/configuracion/exportar-base/', '/configuracion/importar-base/',
                       '/configuracion/restaurar-respaldo/', '/configuracion/descargar-ultimo-backup/'}


def restore_owner_admin():
    """Repara al propietario (is_owner), nunca a quien se llame igual."""
    from flota.models import AppUser
    users = AppUser.objects.filter(is_owner=True)
    users.exclude(role='admin', active=True, web_access_enabled=True,
                  requires_password=True, permissions__isnull=True).update(
        role='admin', active=True, web_access_enabled=True, requires_password=True, permissions=None)
    return users.order_by('pk').first()


# Nombre histórico conservado para comandos y pruebas existentes.
restore_santiago_admin = restore_owner_admin


def has_active_admin_session(request):
    return grant_query(request, '/api/admin/users').exists() or adopt_session_grant(request) is not None


def adopt_session_grant(request):
    """Una verificación hecha en el navegador para la app de escritorio queda atada a la clave
    de la sesión de la app: al volver, la sesión la toma como propia."""
    user, key = getattr(request, 'app_user', None), request.session.session_key
    if not user or not key:
        return None
    grant = AdminGrant.objects.filter(user=user, session_key=key, fingerprint=session_fingerprint(user),
        consumed_at__isnull=True, expires_at__gt=timezone.now()).order_by('-expires_at').first()
    if grant and request.session.get('admin_grant') != str(grant.pk):
        request.session['admin_grant'] = str(grant.pk)
    return grant


def audit_user_change(request, user):
    grant = request.cloud_admin_grant
    from .models import AdminAudit
    AdminAudit.objects.create(actor=request.app_user, target_id=user.pk,
                              action=request.path, google_subject=grant.google_subject)


def client_ip(request):
    # Vercel reemplaza este encabezado en su edge; X-Forwarded-For es manipulable.
    value = request.META.get('HTTP_X_VERCEL_FORWARDED_FOR', '') if os.environ.get('VERCEL') else ''
    value = value.split(',')[-1].strip() if value else request.META.get('REMOTE_ADDR', '')
    try:
        return str(ip_address(value))
    except ValueError:
        return 'unknown'


def admin_action(path):
    if not isinstance(path, str) or urlsplit(path).scheme or urlsplit(path).netloc or '?' in path or '#' in path:
        return False
    try:
        return resolve(path).url_name == 'cloud_user_write'
    except Resolver404:
        return False


@transaction.atomic
def consume_bucket(label, limit, window=timedelta(minutes=10)):
    """Cuota persistente compartida entre funciones; True mientras no supere el límite."""
    now = timezone.now()
    key = salted_hmac('cloud.login', label).hexdigest()
    LoginBucket.objects.get_or_create(key=key)
    row = LoginBucket.objects.select_for_update().get(key=key)
    if now - row.started_at >= window:
        row.started_at, row.attempts = now, 0
    row.attempts += 1
    row.save(update_fields=['started_at', 'attempts'])
    return row.attempts <= limit


@transaction.atomic
def allow_login(username, ip):
    now = timezone.now()
    LoginBucket.objects.filter(started_at__lt=now - timedelta(hours=24)).delete()
    # Cuota persistente compartida entre todas las funciones, incluso para nombres inexistentes.
    for label, limit in ((f'ip:{ip}', 30), (f'account:{username.casefold()}', 10)):
        if not consume_bucket(label, limit):
            return False
    return True


def grant_query(request, action):
    if not admin_action(action):
        return AdminGrant.objects.none()
    return AdminGrant.objects.filter(
        pk=request.session.get('admin_grant'), user=request.app_user,
        session_key=request.session.session_key, fingerprint=session_fingerprint(request.app_user),
        consumed_at__isnull=True, expires_at__gt=timezone.now())


@transaction.atomic
def active_grant(request, action):
    """Devuelve la verificación vigente sin consumirla: vale hasta ADMIN_VERIFICATION_TTL."""
    return grant_query(request, action).select_for_update().first()


consume_grant = active_grant
