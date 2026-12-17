from urllib.parse import urlsplit
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.crypto import constant_time_compare
from flota.access import current_app_user, logout_app_user, session_fingerprint

# La pantalla sin conexión y el service worker no contienen datos: los datos llegan con sesión.
PUBLIC = {'cloud_login', 'cloud_csrf', 'cloud_health', 'manifest', 'cloud_google_recovery', 'cloud_google_callback',
          'cloud_device_login', 'cloud_google_handoff_confirm',
          'service_worker', 'offline_shell',
          # Revisión periódica de notificaciones: se autentica con su propia clave (NOTIFY_CRON_TOKEN).
          'push_cron'}
LEGACY_WRITES = {'password_change'}
BACKUP_VIEWS = {'database_export', 'database_import', 'database_restore', 'database_download'}
FICHADOR_PATH = '/api/fichador/fichadas'

class CloudGuard:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = getattr(settings, 'APP_ORIGIN', '')
        # El agente del MB360 no sigue redirecciones: su receptor responde en cualquier
        # host de ALLOWED_HOSTS para que un dominio distinto no corte la sincronización.
        machine_endpoint = request.path == FICHADOR_PATH and request.method == 'POST'
        if origin and not machine_endpoint and request.get_host() != urlsplit(origin).netloc:
            if request.method in ('GET', 'HEAD'):
                return redirect(origin + request.get_full_path(), permanent=True)
            return JsonResponse({'error': 'Usá el dominio principal para iniciar sesión.'}, status=400)
        response = self.get_response(request)
        response["Cache-Control"] = "private, no-store"
        from .devices import set_device_cookie
        return set_device_cookie(request, response)

    def process_view(self, request, view_func, view_args, view_kwargs):
        name = request.resolver_match.url_name
        if name == 'fichador_receive':
            # Only this endpoint authenticates its own bearer token, without a session.
            from flota.fichador import recibir_fichadas
            if view_func is recibir_fichadas:
                return None
        if name in PUBLIC:
            if name == 'cloud_google_callback':
                current_app_user(request)
            return None
        user = current_app_user(request)
        if user and user.is_owner and not (
                user.can_manage_all and user.permissions is None and user.web_access_enabled and user.requires_password):
            from .security import restore_owner_admin
            repaired = restore_owner_admin()
            if repaired and session_fingerprint(repaired) == request.session.get('app_auth_hash'):
                user = request.app_user = repaired
        if user and user.must_change_password:
            # Con la contraseña inicial sólo entra quien verificó con Google, para definir una nueva.
            from .security import has_active_admin_session
            if not has_active_admin_session(request):
                user = None
        if not user or not user.requires_password or not constant_time_compare(
                request.session.get('app_auth_hash', ''), session_fingerprint(user)):
            # Equipo de confianza (PC de Garita): entra solo con su usuario.
            from .devices import login_with_device
            if hasattr(request, 'app_user'):
                delattr(request, 'app_user')
            device_user = login_with_device(request)
            if device_user:
                user = device_user
        if not user or not user.requires_password or not constant_time_compare(
                request.session.get('app_auth_hash', ''), session_fingerprint(user)):
            logout_app_user(request)
            if request.path.startswith('/api/'):
                return JsonResponse({'error': 'Iniciá sesión.'}, status=401)
            return redirect('login')
        from .devices import touch
        try:
            from django.db import transaction
            with transaction.atomic():  # punto de guardado: un error no arruina la transacción de la página
                touch(request, user)
        except Exception:  # anotar el equipo nunca frena la página
            import logging
            logging.getLogger(__name__).warning('No se pudo registrar el equipo', exc_info=True)
        if view_func.__name__ in {'user_create', 'user_edit', 'user_toggle_password_required'} and request.method == 'POST':
            from .security import grant_query
            request.cloud_admin_grant = grant_query(request, '/api/admin/users').first()
            if not request.cloud_admin_grant:
                return JsonResponse({'error': 'Verificá con Google desde la tabla de usuarios antes de guardar.',
                                     'verify': '/oauth/google/iniciar/?next=/usuarios/'}, status=403)
        if view_func.__name__ in LEGACY_WRITES:
            if request.method in ('GET', 'HEAD'):
                from django.urls import reverse
                return redirect(reverse('cloud_user_form', kwargs={'pk': view_kwargs.get('pk', user.pk)}))
            return JsonResponse({'error': 'Usá el panel web con verificación de Google.'}, status=403)
        is_backup = name in BACKUP_VIEWS or view_func.__name__ in BACKUP_VIEWS
        if is_backup:
            from flota.permissions import is_emergency_restore_internal_user
            if not is_emergency_restore_internal_user(user):
                return JsonResponse({'error': 'Solo el propietario puede administrar respaldos.'}, status=403)
            # Los respaldos contienen todos los datos personales: exigen Google además de la contraseña.
            from .security import has_active_admin_session
            if not has_active_admin_session(request):
                from django.urls import reverse
                from urllib.parse import urlencode
                verify = reverse('cloud_google_start') + '?' + urlencode(
                    {'action': '/api/admin/users', 'next': request.path})
                if request.method in ('GET', 'HEAD'):
                    return redirect(verify)
                return JsonResponse({'error': 'Verificá tu identidad con Google antes de usar los respaldos.',
                                     'verify': verify}, status=403)
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.FILES:
            if not is_backup and not getattr(settings, 'MEDIA_CONFIGURED', False):
                return JsonResponse({'error': 'Falta configurar el almacenamiento de adjuntos.'}, status=503)
            limit = settings.MAX_BACKUP_UPLOAD_BYTES if is_backup else settings.MAX_UPLOAD_BYTES
            if sum(f.size for values in request.FILES.lists() for f in values[1]) > limit:
                kind = 'respaldos' if is_backup else 'adjuntos'
                return JsonResponse({'error': f'El máximo total de {kind} es {limit / (1024 * 1024):g} MB por solicitud.'}, status=413)
        return None
