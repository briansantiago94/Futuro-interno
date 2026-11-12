from django.db import migrations


def restore(apps, schema_editor):
    apps.get_model('flota', 'AppUser').objects.using(schema_editor.connection.alias).filter(
        name__iexact='santiago').update(role='admin', active=True, web_access_enabled=True,
                                      requires_password=True, permissions=None)


class Migration(migrations.Migration):
    dependencies = [('cloud', '0002_enforce_rls_hardening')]
    operations = [migrations.RunPython(restore, migrations.RunPython.noop)]
