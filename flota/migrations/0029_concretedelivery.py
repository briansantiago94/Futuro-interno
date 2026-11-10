from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [("flota", "0028_movement_peaje_y_carga")]

    operations = [
        migrations.CreateModel(
            name="ConcreteDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("remittance_number", models.CharField(max_length=80, verbose_name="número de remito")),
                ("cubic_meters", models.DecimalField(decimal_places=2, max_digits=8, verbose_name="m³ de hormigón")),
                ("destination", models.CharField(max_length=160, verbose_name="obra/destino")),
                ("entered_at", models.DateTimeField(default=django.utils.timezone.now, verbose_name="hora de entrada")),
                ("exited_at", models.DateTimeField(blank=True, null=True, verbose_name="hora de salida")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creado")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="actualizado")),
            ],
            options={"verbose_name": "ingreso de hormigón", "verbose_name_plural": "ingresos de hormigón", "ordering": ["-entered_at", "-id"]},
        ),
    ]
