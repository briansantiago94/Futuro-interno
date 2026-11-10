from django.db import migrations


def reset_data_keep_users(apps, schema_editor):
    """Paso retirado: ninguna instalación o actualización elimina datos."""


class Migration(migrations.Migration):
    dependencies = [("flota", "0036_supplier_supplierdelivery")]
    operations = [migrations.RunPython(reset_data_keep_users)]
