from django.db import migrations


def repair_attendance_ids(apps, schema_editor):
    """Reparación automática retirada: conservar fichadas y días al actualizar."""


class Migration(migrations.Migration):
    dependencies = [
        ("flota", "0026_alter_staffgroup_notes_and_more"),
    ]

    operations = [
        migrations.RunPython(repair_attendance_ids, migrations.RunPython.noop),
    ]
