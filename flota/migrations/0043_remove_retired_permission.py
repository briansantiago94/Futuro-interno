import uuid
from django.db import migrations


def remove_retired_permission(apps, schema_editor):
    users = apps.get_model('flota', 'AppUser')
    for user in users.objects.exclude(permissions=None).iterator():
        if isinstance(user.permissions, list) and 'analysis.use' in user.permissions:
            users.objects.filter(pk=user.pk).update(
                permissions=[key for key in user.permissions if key != 'analysis.use'],
                session_version=uuid.uuid4())


class Migration(migrations.Migration):
    dependencies = [('flota', '0042_web_mfa_operations_and_deduplication')]
    operations = [migrations.RunPython(remove_retired_permission, migrations.RunPython.noop)]
