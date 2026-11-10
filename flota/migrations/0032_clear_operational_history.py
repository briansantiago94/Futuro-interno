from django.db import migrations


def clear_operational_history(apps, schema_editor):
    """Paso histórico retirado: actualizar la aplicación nunca limpia el historial.

    Se conserva el nombre y la dependencia para bases que ya lo aplicaron.
    Las bases antiguas avanzan sin eliminar registros ni archivos.
    """


class Migration(migrations.Migration):
    dependencies = [
        ("flota", "0031_repair_attendance_ids_by_longest_number"),
    ]

    operations = [
        migrations.RunPython(clear_operational_history, migrations.RunPython.noop),
    ]
