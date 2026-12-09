import logging
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.files.storage import default_storage
from django.http import FileResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods
from django.db import transaction

from . import backups

logger = logging.getLogger(__name__)


class TemporaryDownload:
    def __init__(self, path):
        self.path = path
        self.file = path.open('rb')

    def __getattr__(self, name):
        return getattr(self.file, name)

    def close(self):
        self.file.close()
        self.path.unlink(missing_ok=True)


def persist_backup(path):
    if not getattr(settings, 'MEDIA_CONFIGURED', False):
        return ''
    with path.open('rb') as stream:
        return default_storage.save('respaldos/' + timezone.now().strftime('%Y%m%d-%H%M%S-%f') + path.suffix, File(stream))


@require_GET
@transaction.non_atomic_requests
def download(request):
    path = None
    try:
        json_format = request.GET.get('formato') in {'json', 'json.gz'}
        path, counts = backups.export_json() if json_format else backups.export_sqlite()
        try:
            stored = persist_backup(path)
        except Exception:
            logger.exception('No se pudo almacenar la copia remota del respaldo descargado')
            stored = ''
        backups.record_backup(counts, stored)
        suffix = '.json.gz' if json_format else '.sqlite3'
        response = FileResponse(TemporaryDownload(path), as_attachment=True,
            filename='backup-db-futuro-' + timezone.localtime().strftime('%Y%m%d-%H%M%S') + suffix)
        response['X-Backup-Records'] = str(sum(counts.values()))
        response['Cache-Control'] = 'private, no-store'
        return response
    except Exception:
        if path:
            path.unlink(missing_ok=True)
        logger.exception('No se pudo generar el respaldo')
        return JsonResponse({'error': 'No se pudo generar el respaldo íntegro. No se modificaron datos.'}, status=503)


def page_context(**extra):
    latest = backups.last_backup()
    if latest:
        latest = dict(latest)
        latest['generated_at'] = datetime.fromisoformat(latest['generated_at'])
    return {'cloud_backup': True, 'last_backup': latest,
            'max_backup_upload_mb': settings.MAX_BACKUP_UPLOAD_BYTES // (1024 * 1024), **extra}


@require_http_methods(['GET', 'POST'])
@transaction.non_atomic_requests
def backup_page(request):
    if request.GET.get('formato'):
        return download(request)
    error = None
    result = None
    if request.method == 'POST':
        uploaded = request.FILES.get('database_file')
        if not uploaded or not uploaded.name.lower().endswith(('.db', '.sqlite', '.sqlite3', '.json', '.json.gz')):
            return HttpResponseBadRequest('Seleccioná un backup-db SQLite o un JSON de Futuro.')
        if request.POST.get('confirmation') != 'IMPORTAR':
            return HttpResponseBadRequest('Escribí IMPORTAR para confirmar la actualización por ID.')
        if not getattr(settings, 'MEDIA_CONFIGURED', False):
            return JsonResponse({'error': 'Configurá almacenamiento privado para guardar la copia anterior a la importación.'}, status=503)
        suffix = '.gz' if uploaded.name.lower().endswith('.json.gz') else Path(uploaded.name).suffix.lower()
        path = backups.temporary_path(suffix)
        snapshot = None
        try:
            with path.open('wb') as stream:
                for chunk in uploaded.chunks():
                    stream.write(chunk)
            # La copia previa debe quedar fuera de /tmp antes de cambiar un solo registro.
            snapshot, counts = backups.export_sqlite(redact=False)
            stored = persist_backup(snapshot)
            backups.record_backup(counts, stored)
            imported = backups.import_records(path)
            result = {'records': sum(imported.values()), 'tables': len(imported)}
        except (ValueError, TypeError) as exc:
            error = str(exc)
        except Exception:
            logger.exception('Importación revertida')
            error = 'La importación se revirtió por completo. Revisá el esquema y las relaciones del archivo.'
        finally:
            path.unlink(missing_ok=True)
            if snapshot:
                snapshot.unlink(missing_ok=True)
    return render(request, 'flota/emergency_restore.html', page_context(error=error, imported=result), status=400 if error else 200)
