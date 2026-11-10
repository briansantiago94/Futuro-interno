from django.db import migrations


def repair_attendance_ids_by_longest_number(apps, schema_editor):
    """Reparación automática retirada: conservar fichadas y días al actualizar."""


class Migration(migrations.Migration):
    dependencies = [
        ("flota", "0030_remove_invalid_attendance_id_one"),
    ]

    operations = [
        migrations.RunPython(repair_attendance_ids_by_longest_number, migrations.RunPython.noop),
    ]
