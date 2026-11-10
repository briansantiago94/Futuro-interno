from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0032_clear_operational_history")]

    operations = [
        migrations.AddField(
            model_name="accessentry",
            name="exited_at",
            field=models.DateTimeField("fecha y hora de salida", blank=True, null=True),
        ),
    ]
