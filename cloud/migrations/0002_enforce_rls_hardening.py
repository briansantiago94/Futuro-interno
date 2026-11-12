from django.db import migrations


def harden(apps, schema_editor):
    from cloud.database_security import apply_postgresql_exposure_hardening
    apply_postgresql_exposure_hardening(schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [('cloud', '0001_initial')]
    operations = [migrations.RunPython(harden, migrations.RunPython.noop)]
