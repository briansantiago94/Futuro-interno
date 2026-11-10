"""Nombres Windows basados en el período ya validado por el reporte."""
import re
import unicodedata


def report_filename(request, module, period_label, extension='pdf'):
    def safe(value):
        value = unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode()
        value = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '-', value)
        return re.sub(r'\s+', '_', value).strip(' ._-')
    period = str(period_label or 'Todos los registros')
    parts = ['Reporte', safe(module)[:45]]
    if re.fullmatch(r'\d{2}/\d{2}/\d{4}', period):
        parts.insert(1, 'Diario')
    for field, label in [('driver', 'Chofer'), ('worksite', 'Destino'), ('destination', 'Destino')]:
        value = request.GET.get(field, '').strip()
        if value and value.casefold() not in period.casefold():
            parts.append(safe(label+' '+value)[:45])
    parts.append(safe(period)[:100])
    stem = '_'.join(part for part in parts if part)[:185].rstrip(' ._-')
    return stem+'.'+extension
