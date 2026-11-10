from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0038_appuser_permissions")]

    operations = [
        migrations.AlterField(
            model_name="accessentry",
            name="driver_name",
            field=models.CharField("conductor", max_length=255),
        ),
        migrations.AlterField(
            model_name="accessentry",
            name="vehicle_text",
            field=models.CharField("vehículo", max_length=255),
        ),
        migrations.AddField(
            model_name="worksite",
            name="toll_vehicles",
            field=models.ManyToManyField(
                blank=True,
                related_name="toll_worksites",
                to="flota.vehicle",
                verbose_name="patentes que pagan peaje",
            ),
        ),
    ]
