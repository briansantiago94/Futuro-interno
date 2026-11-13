from functools import wraps
from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac
from django.middleware.csrf import rotate_token

from django.shortcuts import redirect, render

from .models import AppUser
from .permissions import allowed


SESSION_USER_KEY = "app_user_id"


def session_fingerprint(user):
    return salted_hmac('flota.local.session',
        f'{user.pk}:{user.session_version}:{user.password_hash}:{user.active}:{user.requires_password}').hexdigest()


def current_app_user(request):
    cached_user = getattr(request, "app_user", None)
    if cached_user:
        return cached_user

    user_id = request.session.get(SESSION_USER_KEY)
    if not user_id:
        return None

    try:
        user = AppUser.objects.get(pk=user_id, active=True)
    except AppUser.DoesNotExist:
        request.session.pop(SESSION_USER_KEY, None)
        return None


    request.app_user = user
    return user


def login_app_user(request, user):
    request.session.cycle_key()
    rotate_token(request)
    request.session[SESSION_USER_KEY] = user.pk
    request.session['app_auth_hash'] = session_fingerprint(user)
    request.app_user = user


def logout_app_user(request):
    if getattr(settings, 'CLOUD_MODE', False) and request.session.session_key:
        from django.utils import timezone
        from cloud.models import AdminGrant
        AdminGrant.objects.filter(
            session_key=request.session.session_key, consumed_at__isnull=True,
        ).update(consumed_at=timezone.now())
    request.session.flush()
    if hasattr(request, "app_user"):
        delattr(request, "app_user")


def require_app_user(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = current_app_user(request)
        if not user:
            return redirect("login")
        if allowed(user, view_func.__name__, request.method) is False:
            return render(request, "flota/access_denied.html", status=403)
        return view_func(request, *args, **kwargs)

    return wrapper


def require_full_access(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = current_app_user(request)
        if not user:
            return redirect("login")
        permitted = allowed(user, view_func.__name__, request.method)
        if permitted is False or (permitted is None and not user.can_manage_all):
            return render(request, "flota/access_denied.html", status=403)
        return view_func(request, *args, **kwargs)

    return wrapper
