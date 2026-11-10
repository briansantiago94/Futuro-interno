from django.db import transaction
from .models import Configuration

def load():
    row = Configuration.objects.filter(pk=1).first()
    return dict(row.values) if row else {}

@transaction.atomic
def update(updates):
    Configuration.objects.get_or_create(pk=1)
    row = Configuration.objects.select_for_update().get(pk=1)
    row.values = {**row.values, **updates}
    row.save(update_fields=['values'])
    return row.values
