from urllib.parse import urlsplit
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.crypto import constant_time_compare
from flota.access import current_app_user, logout_app_user, session_fingerprint

PUBLIC = {'cloud_login', 'cloud_csrf', 'cloud_health', 'manifest', 'cloud_google_recovery', 'cloud_google_callback'}
LEGACY_WRITES = {'password_change'}
BACKUP_VIEWS = {'database_export', 'database_import', 'database_restore', 'database_download'}

class CloudGuard:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = getattr(settings, 'APP_ORIGIN', '')
        if origin and request.get_host() != urlsplit(origin).netloc:
            if request.method in ('GET', 'HEAD'):
                return redirect(origin + request.get_full_path(), permanent=True)
            return JsonResponse({'error': 'Usá el dominio principal para iniciar sesión.'}, status=400)
        response = self.get_response(request)
        response["Cache-Control"] = "private, no-store"
        return response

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
        if user and user.name.casefold() == 'santiago' and not (
                user.can_manage_all and user.permissions is None and user.web_access_enabled and user.requires_password):
            from .security import restore_santiago_admin
            repaired = restore_santiago_admin()
            if repaired and session_fingerprint(repaired) == request.session.get('app_auth_hash'):
                user = request.app_user = repaired
        if not user or not user.requires_password or not constant_time_compare(
                request.session.get('app_auth_hash', ''), session_fingerprint(user)):
            logout_app_user(request)
            if request.path.startswith('/api/'):
                return JsonResponse({'error': 'Iniciá sesión.'}, status=401)
            return redirect('login')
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
                return JsonResponse({'error': 'Solo Santiago puede administrar respaldos.'}, status=403)
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.FILES:
            if not is_backup and not getattr(settings, 'MEDIA_CONFIGURED', False):
                return JsonResponse({'error': 'Falta configurar el almacenamiento de adjuntos.'}, status=503)
            limit = settings.MAX_BACKUP_UPLOAD_BYTES if is_backup else settings.MAX_UPLOAD_BYTES
            if sum(f.size for values in request.FILES.lists() for f in values[1]) > limit:
                kind = 'respaldos' if is_backup else 'adjuntos'
                return JsonResponse({'error': f'El máximo total de {kind} es {limit / (1024 * 1024):g} MB por solicitud.'}, status=413)
        return None
