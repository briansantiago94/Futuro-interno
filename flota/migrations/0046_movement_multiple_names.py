from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0045_operation_json_response")]
    operations = [
        migrations.AlterField(model_name="movement", name="driver_name", field=models.TextField("conductor")),
        migrations.AlterField(model_name="movement", name="destination", field=models.TextField("obra/destino", blank=True)),
    ]
