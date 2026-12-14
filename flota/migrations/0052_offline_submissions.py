import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0051_movement_has_trash")]

    operations = [
        migrations.AddField(
            model_name="movement",
            name="loaded_offline",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="La salida o la entrada se registró sin internet y se envió al volver la conexión.",
                verbose_name="cargado sin conexión",
            ),
        ),
        migrations.CreateModel(
            name="OfflineSubmission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("client_id", models.UUIDField(unique=True, verbose_name="código del dispositivo")),
                ("kind", models.CharField(choices=[("departure", "Salida"), ("entry", "Entrada")], max_length=12, verbose_name="tipo")),
                ("status", models.CharField(choices=[("ok", "Registrado"), ("error", "Con problema"), ("discarded", "Descartado")], max_length=10, verbose_name="estado")),
                ("was_offline", models.BooleanField(default=False, verbose_name="cargado sin conexión")),
                ("occurred_at", models.DateTimeField(blank=True, null=True, verbose_name="hora del registro")),
                ("device", models.CharField(blank=True, max_length=120, verbose_name="equipo")),
                ("user_name", models.CharField(blank=True, max_length=80, verbose_name="usuario")),
                ("payload", models.JSONField(blank=True, default=dict, verbose_name="datos enviados")),
                ("errors", models.JSONField(blank=True, default=list, verbose_name="problemas")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="recibido")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="actualizado")),
                ("movement", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="offline_submissions", to="flota.movement", verbose_name="movimiento")),
            ],
            options={
                "verbose_name": "envío de Portería",
                "verbose_name_plural": "envíos de Portería",
                "indexes": [models.Index(fields=["status", "-created_at"], name="flota_offline_status_idx")],
            },
        ),
    ]
