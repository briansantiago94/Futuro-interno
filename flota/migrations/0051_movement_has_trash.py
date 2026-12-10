from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0050_vehicle_kind")]

    operations = [
        migrations.AddField(
            model_name="movement",
            name="has_trash",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="El vehículo llevó o trajo basura en este viaje.",
                verbose_name="con basura",
            ),
        ),
    ]
