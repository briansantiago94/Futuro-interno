from django.db import migrations


def install(apps, schema_editor):
    from cloud.database_security import install_rls_trigger
    install_rls_trigger(schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [('cloud', '0003_restore_santiago_admin')]
    operations = [migrations.RunPython(install, migrations.RunPython.noop)]
