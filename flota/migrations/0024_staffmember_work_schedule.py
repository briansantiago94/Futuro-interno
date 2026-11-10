from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0023_attendanceimport_duplicate_punches_and_more")]

    operations = [
        migrations.AddField(
            model_name="staffmember",
            name="work_schedule",
            field=models.CharField(
                choices=[
                    ("morning", "Mañana (07:30 a 16:00)"),
                    ("afternoon", "Tarde (16:00 a 22:00)"),
                    ("night_0710", "Noche (22:00 a 07:10)"),
                    ("night_0720", "Noche (22:00 a 07:20)"),
                    ("weekend_guard", "Guardia fin de semana (06:00 a 06:00)"),
                ],
                default="morning",
                max_length=20,
                verbose_name="jornada asignada",
            ),
        )
    ]
