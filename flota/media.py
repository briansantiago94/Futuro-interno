"""Archivos subidos del escritorio servidos por Django, con los mismos permisos que sus pantallas.

En la web los adjuntos usan URLs firmadas del almacenamiento privado; esta vista sólo
existe en el escritorio, donde antes Electron leía /media/ directo del disco.
"""
import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.views.decorators.http import require_GET

from .access import current_app_user
from .permissions import allowed

# Las fotos de perfil se muestran en la pantalla de ingreso, antes de iniciar sesión.
PUBLIC_FOLDERS = {'usuarios'}
# Carpeta -> vista cuyos permisos se reutilizan.
PROTECTED_FOLDERS = {'asistencia': 'attendance_import_detail', 'excel': 'spreadsheet_detail'}
ACTIVE_EXTENSIONS = {'.html', '.htm', '.xhtml', '.xml', '.svg', '.js', '.mjs'}


def can_open(user, folder):
    if folder in PUBLIC_FOLDERS:
        return True
    if user is None:
        return False
    view_name = PROTECTED_FOLDERS.get(folder)
    if view_name is None:
        return user.can_manage_all
    permitted = allowed(user, view_name, 'GET')
    return permitted is True or (permitted is None and user.can_manage_all)


@require_GET
def media_file(request, path):
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        raise Http404('No se encontró el archivo.')
    folder = target.relative_to(root).parts[0]
    if not can_open(current_app_user(request), folder):
        return HttpResponseForbidden('No tenés permiso para abrir este archivo.')
    extension = target.suffix.lower()
    active = extension in ACTIVE_EXTENSIONS
    content_type = 'application/octet-stream' if active else (mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
    response = FileResponse(target.open('rb'), content_type=content_type, as_attachment=active)
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-cache'
    return response
