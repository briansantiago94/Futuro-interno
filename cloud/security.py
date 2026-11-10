from datetime import timedelta
from urllib.parse import urlsplit
from django.db import transaction
from django.urls import resolve, Resolver404
from django.utils import timezone
from django.utils.crypto import salted_hmac
from flota.access import session_fingerprint
from .models import LoginBucket, AdminGrant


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
    return AdminGrant.objects.filter(
        pk=request.session.get('admin_grant'), user=request.app_user,
        session_key=request.session.session_key, fingerprint=session_fingerprint(request.app_user),
        action=action, consumed_at__isnull=True, expires_at__gt=timezone.now())


@transaction.atomic
def consume_grant(request, action):
    grant = grant_query(request, action).select_for_update().first()
    if not grant:
        return None
    grant.consumed_at = timezone.now()
    grant.save(update_fields=['consumed_at'])
    request.session.pop('admin_grant', None)
    return grant
