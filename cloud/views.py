import base64
import functools
import hashlib
import json
import secrets
from importlib import import_module
from urllib.parse import urlencode
import requests
from django.conf import settings
from django.core import signing
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from flota.access import current_app_user, login_app_user, logout_app_user, session_fingerprint
from flota.models import AppUser
from flota.permissions import KEYS
from .models import AdminGrant, AdminAudit, Provision
from flota.pwa import manifest  # noqa: F401 (cloud/urls.py la usa como views.manifest)
from .security import (allow_login, admin_action, active_grant, client_ip, ADMIN_VERIFICATION_TTL,
                       VERIFIED_NEXT_PATHS, restore_owner_admin)

# Hash señuelo con el mismo algoritmo/costo; no corresponde a ninguna cuenta.
@functools.cache
def dummy_hash():
    """Hash de relleno para igualar tiempos de login; se calcula una vez, al primer uso."""
    return make_password(secrets.token_urlsafe(32))


def payload(request):
    if request.content_type == 'application/json':
        value = json.loads(request.body)
        if not isinstance(value, dict):
            raise ValueError('Se esperaba un objeto JSON.')
        return value
    return request.POST.dict()


@require_GET
def health(request):
    # No expone configuraciones ni comprueba credenciales.
    return JsonResponse({'status': 'ok'})


@require_GET
def csrf(request):
    response = JsonResponse({'csrfToken': get_token(request)})
    response['Cache-Control'] = 'no-store'
    return response


@require_http_methods(['GET', 'POST'])
def login(request):
    # Lista de perfiles con foto, a pedido del propietario. La página no escribe en la base
    # y omite cuentas con la contraseña inicial pública, que igual no pueden ingresar.
    def login_page(error=None, selected_username='', status=200):
        users = (AppUser.objects.filter(active=True, requires_password=True, must_change_password=False)
                 .only('name', 'photo').order_by('pk'))
        from .devices import PAUSE_COOKIE, trusted_device
        device = trusted_device(request)
        failed = request.GET.get('equipo') == 'no'
        response = render(request, 'cloud/login.html', {
            'login_users': users, 'selected_username': selected_username,
            'error': error or ('Este equipo no coincide con el de confianza: ingresá con la contraseña.' if failed else None),
            'trusted_device': device if device and not failed else None,
            # En el navegador entra solo apenas calcula la huella (salvo que hayan tocado «Cambiar usuario»).
            'device_auto': bool(device and not failed and not device.hwid_hash and not request.COOKIES.get(PAUSE_COOKIE)),
        }, status=status)
        response['Cache-Control'] = 'no-store'
        return response

    if request.method == 'GET':
        from .devices import login_with_device
        if request.path == '/ingresar/' and login_with_device(request):
            return redirect('/')
        return login_page()
    if not Provision.objects.filter(pk=1).exists():
        return JsonResponse({'error': 'Los perfiles web todavía no fueron inicializados.'}, status=503)
    try:
        data = payload(request)
        name = str(data.get('username', '')).strip()[:80]
        password = data.get('password', '')
        if not isinstance(password, str) or len(password) > 1024:
            raise ValueError()
    except (ValueError, UnicodeError):
        return JsonResponse({'error': 'Solicitud inválida.'}, status=400)
    if not allow_login(name, client_ip(request)):
        return JsonResponse({'error': 'Demasiados intentos. Esperá diez minutos.'}, status=429)
    user = AppUser.objects.filter(name__iexact=name, active=True).first()
    valid = check_password(password, user.password_hash if user and user.requires_password else dummy_hash())
    if not user or not user.requires_password or not valid:
        if request.path.startswith('/api/'):
            return JsonResponse({'error': 'Usuario o contraseña incorrectos.'}, status=401)
        return login_page('Usuario o contraseña incorrectos.', name, status=401)
    if user.must_change_password:
        # La contraseña inicial es pública: en la web nunca abre una sesión.
        message = ('Esta cuenta todavía tiene la contraseña inicial. Cambiala desde el escritorio '
                   'o pedile al propietario una nueva con verificación de Google.')
        if request.path.startswith('/api/'):
            return JsonResponse({'error': message}, status=403)
        return login_page(message, name, status=403)
    login_app_user(request, user)
    if request.path.startswith('/api/'):
        return JsonResponse({'user': {'id': user.pk, 'name': user.name, 'role': user.role}})
    return redirect('/')


@require_GET
def session(request):
    user = request.app_user
    response = JsonResponse({'user': {'id': user.pk, 'name': user.name, 'role': user.role},
                             'csrfToken': get_token(request)})
    response['Cache-Control'] = 'no-store'
    return response


@require_http_methods(['GET', 'POST'])
def logout(request):
    logout_app_user(request)
    response = JsonResponse({'ok': True}) if request.path.startswith('/api/') else redirect('cloud_login')
    from .devices import COOKIE, PAUSE_COOKIE
    if request.COOKIES.get(COOKIE):
        # En un equipo de confianza, «Cambiar usuario» deja entrar a otra persona
        # hasta que se cierre la app (cookie de sesión).
        response.set_cookie(PAUSE_COOKIE, '1', httponly=True, samesite='Lax',
                            secure=getattr(settings, 'SESSION_COOKIE_SECURE', False))
    return response


def can_manage(request):
    # Un rol histórico nunca reemplaza el segundo factor del propietario.
    user = getattr(request, 'app_user', None)
    return bool(user and (user.can_manage_all or (user.permissions is not None and 'users.manage' in user.permissions)))


def form_path(action):
    return reverse('cloud_user_form', kwargs={'pk': int(action.rsplit('/', 1)[1])}) if action != '/api/admin/users' else reverse('cloud_user_new')


@require_GET
def google_start(request):
    recovery = request.path == '/oauth/google/iniciar/'
    action = '/api/admin/users' if recovery else request.GET.get('action', '')
    if not recovery and (not can_manage(request) or not admin_action(action)):
        return JsonResponse({'error': 'Acción no autorizada.'}, status=403)
    if not all((settings.GOOGLE_ADMIN_EMAIL, settings.GOOGLE_CLIENT_ID, settings.GOOGLE_CLIENT_SECRET)):
        return JsonResponse({'error': 'La autorización de Google todavía no está configurada.'}, status=503)
    next_path = request.GET.get('next', '')
    next_path = next_path if next_path in VERIFIED_NEXT_PATHS else ''
    if recovery:
        next_path = '/usuarios/'
    if is_desktop_app(request):
        return desktop_google_start(request, action, next_path or '/usuarios/')
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    request.session['oauth_flow'] = {'state': state, 'nonce': nonce, 'verifier': verifier,
        'action': action, 'started': timezone.now().timestamp(), 'recovery': recovery, 'next': next_path,
        'fingerprint': '' if recovery else session_fingerprint(request.app_user)}
    return redirect(google_auth_url(state, nonce, verifier))


def google_auth_url(state, nonce, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    params = {'client_id': settings.GOOGLE_CLIENT_ID, 'redirect_uri': settings.APP_ORIGIN + reverse('cloud_google_callback'),
        'response_type': 'code', 'scope': 'openid email', 'state': state, 'nonce': nonce,
        'code_challenge': challenge, 'code_challenge_method': 'S256', 'prompt': 'select_account',
        'claims': json.dumps({'id_token': {'auth_time': {'essential': True}}})}
    return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(params)


# Google no deja iniciar sesión dentro de una app de escritorio (Electron). La app abre Google
# en el navegador de la PC; al volver, el navegador pide confirmar y la verificación queda
# atada a la sesión de la app, que la toma sola (security.adopt_session_grant).
HANDOFF_SALT = 'cloud.google.app-de-escritorio'
HANDOFF_MAX_AGE = 300


def is_desktop_app(request):
    return 'Electron/' in request.META.get('HTTP_USER_AGENT', '')


def session_admin(request):
    """Usuario con sesión válida y permiso de administrar, también en vistas públicas."""
    user = current_app_user(request)
    if user and user.requires_password and constant_time_compare(
            request.session.get('app_auth_hash', ''), session_fingerprint(user)) and can_manage(request):
        return user
    return None


def desktop_google_start(request, action, next_path):
    user = session_admin(request)
    if not user:
        return render(request, 'cloud/google_app.html', {'blocked': True}, status=403)
    if not request.session.session_key:
        request.session.save()
    nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    state = signing.dumps({'s': request.session.session_key, 'u': user.pk, 'r': secrets.token_urlsafe(16)},
                          salt=HANDOFF_SALT, compress=True)
    request.session['oauth_flow'] = {'state': state, 'nonce': nonce, 'verifier': verifier, 'action': action,
        'started': timezone.now().timestamp(), 'recovery': False, 'next': next_path, 'handoff': True,
        'fingerprint': session_fingerprint(user)}
    return render(request, 'cloud/google_app.html', {'google_url': google_auth_url(state, nonce, verifier),
                                                     'next_path': next_path})


def verify_oauth2_token(token, request, audience):
    # Google (y su criptografía) se carga solo al verificar: acelera el arranque en frío.
    from google.oauth2.id_token import verify_oauth2_token as verify
    return verify(token, request, audience)


def _bounded_google_request():
    from google.auth.transport.requests import Request

    class BoundedRequest(Request):
        def __call__(self, *args, **kwargs):
            kwargs['timeout'] = 8
            return super().__call__(*args, **kwargs)
    return BoundedRequest()


def google_claims(request, flow):
    """Canjea el código y valida la identidad; ValueError si no es la cuenta administradora."""
    from google.auth.exceptions import GoogleAuthError
    now = timezone.now()
    try:
        token_response = requests.post('https://oauth2.googleapis.com/token', data={
            'client_id': settings.GOOGLE_CLIENT_ID, 'client_secret': settings.GOOGLE_CLIENT_SECRET,
            'code': request.GET.get('code', ''), 'code_verifier': flow['verifier'], 'grant_type': 'authorization_code',
            'redirect_uri': settings.APP_ORIGIN + reverse('cloud_google_callback')}, timeout=8)
        token_response.raise_for_status()
        # El SDK oficial valida firma, audiencia, emisor y vencimiento.
        claims = verify_oauth2_token(token_response.json()['id_token'], _bounded_google_request(), settings.GOOGLE_CLIENT_ID)
        if (not constant_time_compare(claims.get('nonce', ''), flow['nonce'])
                or claims.get('email_verified') is not True
                or claims.get('email', '').lower() not in getattr(settings, 'FUTURO_ADMIN_GOOGLE_EMAILS', [settings.GOOGLE_ADMIN_EMAIL])
                or not claims.get('sub')
                or not flow['started'] - 30 <= float(claims['iat']) <= now.timestamp() + 30):
            raise ValueError('Identidad no autorizada.')
    except (requests.RequestException, GoogleAuthError, KeyError, TypeError) as error:
        raise ValueError('Google no respondió.') from error
    if not settings.GOOGLE_ADMIN_SUB or not constant_time_compare(claims['sub'], settings.GOOGLE_ADMIN_SUB):
        raise ValueError('Cuenta distinta de la administradora.')
    return claims


def app_session_flow(state):
    """Busca la verificación que inició la app de escritorio (otra sesión) a partir del state firmado."""
    try:
        data = signing.loads(state, salt=HANDOFF_SALT, max_age=HANDOFF_MAX_AGE)
    except signing.BadSignature:
        return None, None, None
    store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=data.get('s'))
    flow = store.get('oauth_flow')
    if not flow or not flow.get('handoff') or not constant_time_compare(state, flow.get('state', '')):
        return None, None, None
    return data, store, flow


def handoff_callback(request, state):
    try:
        signing.loads(state, salt=HANDOFF_SALT)
    except signing.BadSignature:
        return None  # no viene de la app: sigue el camino normal
    data, store, flow = app_session_flow(state)
    if not flow or not 0 <= timezone.now().timestamp() - flow['started'] <= HANDOFF_MAX_AGE:
        return render(request, 'cloud/google_app.html', {'browser_error': 'La verificación venció. Volvé a la app y tocá otra vez “Verificar con Google”.'}, status=403)
    del store['oauth_flow']  # un solo uso
    store.save()
    user = AppUser.objects.filter(pk=data['u'], active=True).first()
    if not user or session_fingerprint(user) != flow['fingerprint'] or store.get('app_auth_hash') != flow['fingerprint']:
        return render(request, 'cloud/google_app.html', {'browser_error': 'La sesión de la app ya no es válida. Volvé a ingresar en la app.'}, status=403)
    try:
        claims = google_claims(request, flow)
    except ValueError:
        return render(request, 'cloud/google_app.html', {'browser_error': 'Google no pudo verificar la cuenta administradora. Volvé a intentarlo desde la app.'}, status=403)
    # La confirmación viaja firmada en el formulario y no en la sesión del navegador: ese navegador
    # no tiene sesión en la web, y cualquier pedido suyo (por ejemplo el ícono) la vacía.
    confirm = signing.dumps({'s': data['s'], 'u': user.pk, 'f': flow['fingerprint'], 'sub': claims['sub'],
                             'action': flow['action']}, salt=HANDOFF_CONFIRM_SALT, compress=True)
    return render(request, 'cloud/google_app.html', {'confirm_user': user, 'confirm_token': confirm})


HANDOFF_CONFIRM_SALT = 'cloud.google.app-de-escritorio.confirmar'


@require_POST
def google_handoff_confirm(request):
    try:
        pending = signing.loads(request.POST.get('confirmacion', ''), salt=HANDOFF_CONFIRM_SALT, max_age=HANDOFF_MAX_AGE)
    except signing.BadSignature:
        pending = None
    now = timezone.now()
    user = pending and AppUser.objects.filter(pk=pending['u'], active=True).first()
    if not user or session_fingerprint(user) != pending['f'] or not admin_action(pending['action']):
        return render(request, 'cloud/google_app.html', {'browser_error': 'La autorización venció. Volvé a intentarlo desde la app.'}, status=403)
    AdminGrant.objects.filter(user=user, consumed_at__isnull=True).update(consumed_at=now)
    AdminGrant.objects.create(user=user, session_key=pending['s'], fingerprint=pending['f'], action=pending['action'],
                              expires_at=now + ADMIN_VERIFICATION_TTL, google_subject=pending['sub'])
    return render(request, 'cloud/google_app.html', {'confirmed': True})


@require_GET
def google_status(request):
    from .security import has_active_admin_session
    response = JsonResponse({'verificado': has_active_admin_session(request)})
    response['Cache-Control'] = 'no-store'
    return response


@require_GET
def google_callback(request):
    from google.auth.exceptions import GoogleAuthError
    flow = request.session.pop('oauth_flow', None)
    now = timezone.now()
    if not flow and request.GET.get('state', ''):
        handoff = handoff_callback(request, request.GET['state'])
        if handoff:
            return handoff
    recovery = bool(flow and flow.get('recovery'))
    if (not flow or (not recovery and not can_manage(request)) or not constant_time_compare(request.GET.get('state', ''), flow['state'])
            or not 0 <= now.timestamp() - flow['started'] <= 300
            or (not recovery and flow['fingerprint'] != session_fingerprint(request.app_user)) or not admin_action(flow['action'])):
        return JsonResponse({'error': 'Verificación vencida o inválida. Volvé a iniciarla.'}, status=403)
    try:
        token_response = requests.post('https://oauth2.googleapis.com/token', data={
            'client_id': settings.GOOGLE_CLIENT_ID, 'client_secret': settings.GOOGLE_CLIENT_SECRET,
            'code': request.GET.get('code', ''), 'code_verifier': flow['verifier'], 'grant_type': 'authorization_code',
            'redirect_uri': settings.APP_ORIGIN + reverse('cloud_google_callback')}, timeout=8)
        token_response.raise_for_status()
        # El SDK oficial valida firma, audiencia, emisor y vencimiento.
        claims = verify_oauth2_token(token_response.json()['id_token'], _bounded_google_request(), settings.GOOGLE_CLIENT_ID)
        if (not constant_time_compare(claims.get('nonce', ''), flow['nonce'])
                or claims.get('email_verified') is not True
                or claims.get('email', '').lower() not in getattr(settings, 'FUTURO_ADMIN_GOOGLE_EMAILS', [settings.GOOGLE_ADMIN_EMAIL])
                or not claims.get('sub')
                or not flow['started'] - 30 <= float(claims['iat']) <= now.timestamp() + 30):
            raise ValueError('Identidad no autorizada.')
    except (requests.RequestException, GoogleAuthError, ValueError, KeyError, TypeError):
        return JsonResponse({'error': 'Google no pudo verificar la cuenta administradora. Intentá nuevamente.'}, status=403)
    if not settings.GOOGLE_ADMIN_SUB:
        # Falla cerrado: el email solo no basta para fijar la identidad del propietario.
        # El "sub" no es secreto; se muestra al email ya verificado para configurarlo.
        return JsonResponse({'error': 'Falta GOOGLE_ADMIN_SUB. Configurá esta variable en el servidor y reintentá.',
                             'GOOGLE_ADMIN_SUB': claims['sub']}, status=503)
    if not constant_time_compare(claims['sub'], settings.GOOGLE_ADMIN_SUB):
        return JsonResponse({'error': 'Google no pudo verificar la cuenta administradora. Intentá nuevamente.'}, status=403)
    if recovery:
        user = restore_owner_admin()
        if not user:
            return JsonResponse({'error': 'No existe un propietario configurado.'}, status=403)
        login_app_user(request, user)
    request.session.cycle_key()
    AdminGrant.objects.filter(user=request.app_user, consumed_at__isnull=True).update(consumed_at=now)
    grant = AdminGrant.objects.create(user=request.app_user, session_key=request.session.session_key,
        fingerprint=session_fingerprint(request.app_user), action=flow['action'],
        expires_at=now + ADMIN_VERIFICATION_TTL, google_subject=claims['sub'])
    request.session['admin_grant'] = str(grant.pk)
    next_path = flow.get('next') if flow.get('next') in VERIFIED_NEXT_PATHS else ''
    return redirect(next_path or 'user_list')


@require_GET
def user_form(request, pk=None):
    return redirect('user_edit', pk=pk) if pk else redirect('user_create')


@require_POST
@transaction.atomic
def user_write(request, pk=None):
    if not can_manage(request):
        return JsonResponse({'error': 'Sin permiso.'}, status=403)
    try:
        data = payload(request)
        name = str(data.get('name', '')).strip()
        password = data.get('password', '')
        active = data.get('active', 'true')
        if active not in (True, False, 'true', 'false'):
            raise ValueError()
        permissions = data.get('permissions', [])
        if request.content_type != 'application/json':
            permissions = request.POST.getlist('permissions')
        if not name or len(name) > 80 or not isinstance(permissions, list) or not all(isinstance(p, str) and p in KEYS for p in permissions):
            raise ValueError()
        if not isinstance(password, str) or len(password) > 1024 or (not pk and not password):
            raise ValueError()
        if password:
            validate_password(password)
        if AppUser.objects.filter(name__iexact=name).exclude(pk=pk).exists():
            return JsonResponse({'error': 'El nombre ya existe.'}, status=400)
    except ValidationError as exc:
        # Decir qué requisito falta: "muy corta", "muy común", etc.
        return JsonResponse({'error': 'La contraseña no cumple los requisitos: ' + ' '.join(exc.messages)}, status=400)
    except (ValueError, UnicodeError):
        return JsonResponse({'error': 'Datos inválidos.'}, status=400)
    target = get_object_or_404(AppUser.objects.select_for_update(), pk=pk) if pk else AppUser()
    grant = active_grant(request, request.path)
    if not grant:
        return JsonResponse({'error': 'Verificá tu identidad con Google antes de guardar.',
                             'verify': reverse('cloud_google_start') + '?' + urlencode({'action': request.path})}, status=403)
    target.name = name
    target.role = AppUser.ROLE_OPERATOR
    target.requires_password = True
    target.active = active in (True, 'true')
    target.permissions = sorted(set(permissions))
    if password:
        target.set_password(password)
    target.save()
    AdminAudit.objects.create(actor=request.app_user, target_id=target.pk, action=request.path,
                              google_subject=grant.google_subject)
    if request.content_type == 'application/json':
        return JsonResponse({'ok': True, 'id': target.pk})
    return redirect('cloud_user_form', pk=target.pk)


from flota.access import require_full_access

@require_GET
@require_full_access
def spreadsheet_detail(request, pk):
    import tempfile
    import zipfile
    from pathlib import Path
    from flota.models import SpreadsheetArchive
    from flota.spreadsheet_preview import build_spreadsheet_preview
    archive = get_object_or_404(SpreadsheetArchive, pk=pk)
    try:
        with tempfile.TemporaryDirectory(prefix='futuro-preview-') as temporary:
            local = Path(temporary) / ('preview' + archive.extension)
            with archive.file.open('rb') as source, local.open('wb') as target:
                for chunk in source.chunks():
                    target.write(chunk)
            preview = build_spreadsheet_preview(local, archive.extension)
    except (OSError, zipfile.BadZipFile, ValueError):
        preview = {'available': False, 'message': 'No se pudo generar la vista previa.'}
    return render(request, 'flota/spreadsheet_detail.html', {'archive': archive, 'preview': preview})
