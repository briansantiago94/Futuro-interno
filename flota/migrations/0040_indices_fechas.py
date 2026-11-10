from django.db import migrations, models


class Migration(migrations.Migration):
    """Índices en las fechas que ordenan y filtran historiales, reportes y tableros."""

    dependencies = [("flota", "0039_accessentry_textos_largos_worksite_toll_vehicles")]

    operations = [
        migrations.AddIndex(
            model_name="accessentry",
            index=models.Index(fields=["-entered_at"], name="flota_access_entered_idx"),
        ),
        migrations.AddIndex(
            model_name="attendanceday",
            index=models.Index(fields=["work_date"], name="flota_attendance_date_idx"),
        ),
        migrations.AddIndex(
            model_name="concretedelivery",
            index=models.Index(fields=["entered_at"], name="flota_concrete_entered_idx"),
        ),
        migrations.AddIndex(
            model_name="movement",
            index=models.Index(fields=["-departure_at"], name="flota_movement_departure_idx"),
        ),
        migrations.AddIndex(
            model_name="supplierdelivery",
            index=models.Index(fields=["entered_at"], name="flota_supplier_entered_idx"),
        ),
    ]
