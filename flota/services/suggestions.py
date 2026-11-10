"""Sugerencias calculadas desde el historial local, sin modificar registros."""
import unicodedata
from django.db.models import Count, Max
from ..models import AccessEntry, ConcreteDelivery, FrequentDriver, Movement, WorkSite, Supplier, SupplierDelivery


def ranked_suggestions(kind):
    sources = {
        'driver': [(Movement, 'driver_name', 'departure_at'), (AccessEntry, 'driver_name', 'entered_at')],
        'destination': [(Movement, 'destination', 'departure_at'), (ConcreteDelivery, 'destination', 'entered_at')],
        'vehicle': [(AccessEntry, 'vehicle_text', 'entered_at')],
        'supplier': [(SupplierDelivery, 'supplier_name', 'entered_at')],
    }
    catalogs = {'driver': FrequentDriver, 'destination': WorkSite, 'supplier': Supplier}
    values = {}
    def key(text):
        return unicodedata.normalize('NFKC', ' '.join(text.split())).casefold()
    for model, field, date in sources[kind]:
        rows = model.objects.exclude(**{field: ''}).order_by().values(field).annotate(uses=Count('pk'), last=Max(date))
        for row in rows.iterator():
            # Cada burbuja se cuenta una vez por movimiento, aun en registros históricos repetidos.
            parts = {key(part): ' '.join(part.split()) for part in row[field].splitlines() if part.strip()}
            for normalized, label in parts.items():
                previous = values.get(normalized)
                stamp = row['last'].timestamp() if row['last'] else 0
                if previous is None:
                    values[normalized] = [label, row['uses'], stamp]
                else:
                    previous[1] += row['uses']
                    if stamp > previous[2]: previous[0], previous[2] = label, stamp
    if kind in catalogs:
        for label in catalogs[kind].objects.filter(active=True).values_list('name', flat=True):
            values.setdefault(key(label), [label, 0, 0])
    return [item[0] for item in sorted(values.values(), key=lambda item: (-item[1], -item[2], key(item[0])))][:500]
