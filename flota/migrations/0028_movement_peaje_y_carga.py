from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("flota", "0027_repair_misparsed_attendance_ids"),
    ]

    operations = [
        migrations.AddField(
            model_name="movement",
            name="is_toll",
            field=models.BooleanField(default=False, verbose_name="incluye peaje"),
        ),
        migrations.AddField(
            model_name="movement",
            name="toll_load",
            field=models.CharField(blank=True, max_length=240, verbose_name="carga del peaje"),
        ),
    ]
