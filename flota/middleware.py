from django.conf import settings
from django.http import HttpResponseServerError

from .access import current_app_user
from .permissions import allowed
from .services.database_safety import DatabaseSafetyError, create_automatic_backup
from .services.logging import get_logger


class DatabaseSafetyMiddleware:
    """Crea el único respaldo vigente antes de cada escritura de la aplicación."""

    WRITING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
    MANAGED_BACKUP_PATHS = {
        "/configuracion/exportar-base/",
        "/configuracion/importar-base/",
        "/configuracion/restaurar-respaldo/",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if getattr(settings, 'DESKTOP_POLICY', False):
            return None
        if request.method not in self.WRITING_METHODS:
            return None
        if request.path.startswith("/admin/"):
            return None
        # Estas pantallas crean o consumen su propio respaldo estable. Generar
        # el automático aquí pisaría el archivo justo antes de restaurarlo.
        if request.path in self.MANAGED_BACKUP_PATHS:
            return None
        view_name = getattr(view_func, "__name__", "")
        if view_name in {"login_view", "logout_view"}:
            return None
        user = current_app_user(request)
        if user is None or allowed(user, view_name, request.method) is False:
            return None
        # Django usa una base SQLite en memoria durante los tests. No es un
        # archivo recuperable, por lo que respaldarla produciría un 500 falso.
        if str(settings.DATABASES["default"]["NAME"]).startswith("file:memorydb_"):
            return None
        try:
            create_automatic_backup()
        except DatabaseSafetyError as exc:
            get_logger().error("Operación bloqueada por seguridad: %s", exc)
            return HttpResponseServerError("No se pudo crear el respaldo de seguridad. No se realizó ningún cambio.")
        return None

    def process_exception(self, request, exception):
        get_logger().exception("Error inesperado en %s %s", request.method, request.path, exc_info=exception)
        from django.db import DatabaseError, connection, transaction
        if isinstance(exception, DatabaseError):
            if connection.in_atomic_block:
                transaction.set_rollback(True)
            from django.http import HttpResponse
            from django.template.loader import render_to_string
            # No consultar la base desde el aviso: la transacción puede estar rota.
            return HttpResponse(render_to_string('flota/storage_unavailable.html'), status=503)
        return None


class SharedRevisionMiddleware:
    """Compara y ejecuta dentro del mismo bloqueo SQLite; no existe ventana entre validar y guardar."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, 'DESKTOP_POLICY', False):
            return self.get_response(request)
        import re
        from django.db import connection, transaction
        from django.http import HttpResponse
        from .services.process_lock import storage_lock
        from .services.shared_revision import FIELD, revision, matches, inject_token, token
        from .services import backup_policy
        root = settings.APP_STORAGE_DIR
        with storage_lock(root, '.operations.lock'), transaction.atomic():
            before = revision(connection)
            if getattr(settings, 'STRICT_EXTERNAL_REFRESH', True) and request.method not in ('GET', 'HEAD', 'OPTIONS'):
                supplied = request.POST.get(FIELD) or request.headers.get('X-Futuro-Revision', '')
                if not matches(supplied, before):
                    response = HttpResponse('<!doctype html><html lang="es"><head><meta charset="utf-8"><script src="/static/flota/stale-refresh.js" defer></script></head><body>Los datos cambiaron en otra sesión. Actualizando…</body></html>', status=409)
                    response['X-Futuro-Stale'] = '1'
                    response['Cache-Control'] = 'no-store'
                    return response
            response = self.get_response(request)
            after = revision(connection)
            response['X-Futuro-Revision'] = token(after)
            if after != before and backup_policy.queue is not None:
                transaction.on_commit(backup_policy.queue.schedule)
            if not response.streaming and 'text/html' in response.get('Content-Type', ''):
                html = response.content.decode(response.charset)
                response.content = inject_token(html, after).encode(response.charset)
                response['Content-Length'] = str(len(response.content))
                response['Cache-Control'] = 'no-store'
            return response


class SecurityHeadersMiddleware:
    """CSP sin scripts en línea y sin APIs del navegador que la app no usa."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        policy = getattr(settings, 'CONTENT_SECURITY_POLICY', '')
        if policy and 'Content-Security-Policy' not in response:
            response['Content-Security-Policy'] = policy
        permissions = getattr(settings, 'PERMISSIONS_POLICY', '')
        if permissions and 'Permissions-Policy' not in response:
            response['Permissions-Policy'] = permissions
        return response
