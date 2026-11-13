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

ADMIN_VERIFICATION_TTL = timedelta(hours=12)


def restore_santiago_admin():
    from flota.models import AppUser
    from django.db.models import Q
    users = AppUser.objects.filter(name__iexact='santiago')
    users.exclude(role='admin', active=True, web_access_enabled=True,
                  requires_password=True, permissions__isnull=True).update(
        role='admin', active=True, web_access_enabled=True, requires_password=True, permissions=None)
    return users.first()


def has_active_admin_session(request):
    return grant_query(request, '/api/admin/users').exists()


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
def allow_login(username, ip):
    now = timezone.now()
    LoginBucket.objects.filter(started_at__lt=now - timedelta(hours=24)).delete()
    # Cuota persistente compartida entre todas las funciones, incluso para nombres inexistentes.
    for label, limit in ((f'ip:{ip}', 30), (f'account:{username.casefold()}', 10)):
        key = salted_hmac('cloud.login', label).hexdigest()
        LoginBucket.objects.get_or_create(key=key)
        row = LoginBucket.objects.select_for_update().get(key=key)
        if now - row.started_at >= timedelta(minutes=10):
            row.started_at, row.attempts = now, 0
        row.attempts += 1
        row.save(update_fields=['started_at', 'attempts'])
        if row.attempts > limit:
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
def consume_grant(request, action):
    grant = grant_query(request, action).select_for_update().first()
    if not grant:
        return None
    return grant
