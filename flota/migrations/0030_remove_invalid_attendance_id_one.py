from django.db import migrations


def preserve_single_digit_attendance_ids(apps, schema_editor):
    """Los IDs de un dígito son válidos y se conservan sin cambios."""


class Migration(migrations.Migration):
    dependencies = [
        ("flota", "0029_concretedelivery"),
    ]

    operations = [
        migrations.RunPython(preserve_single_digit_attendance_ids, migrations.RunPython.noop),
    ]
