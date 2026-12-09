from django.db import migrations, models

# Clasificación inicial de la flota cargada en 0002. Lo que no figura queda sin
# tipo (dibujo genérico) y se elige desde Vehículos.
KIND_BY_NAME = {
    "AYH": "camion",
    "CARGO B": "camion",
    "FNZ": "camion",
    "EYA": "camion",
    "HID": "camion",
    "SAVEIRO": "camioneta",
    "FIORINO": "camioneta",
    "RANGER": "camioneta",
    "GOL": "auto",
    "BOBCAT M": "maquina",
    "CUKUROVA": "maquina",
    "TRACTOR": "maquina",
    "RETRO": "maquina",
    "MINIRETRO": "maquina",
}


def guess_kind(name, identifier):
    name = (name or "").strip().upper()
    if name in KIND_BY_NAME:
        return KIND_BY_NAME[name]
    if (identifier or "").strip().upper().startswith("VIAL"):
        return "maquina"
    if "MOTO" in name:
        return "moto"
    return ""


def classify(apps, schema_editor):
    Vehicle = apps.get_model("flota", "Vehicle")
    for vehicle in Vehicle.objects.filter(kind=""):
        kind = guess_kind(vehicle.name, vehicle.identifier)
        if kind:
            Vehicle.objects.filter(pk=vehicle.pk).update(kind=kind)


class Migration(migrations.Migration):
    dependencies = [("flota", "0049_owner_and_initial_password")]

    operations = [
        migrations.AddField(
            model_name="vehicle",
            name="kind",
            field=models.CharField(
                blank=True,
                choices=[("camion", "Camión"), ("camioneta", "Camioneta"), ("auto", "Auto"), ("maquina", "Máquina"), ("moto", "Moto")],
                default="",
                help_text="Define el dibujo que se muestra en Portería, salidas e historial.",
                max_length=12,
                verbose_name="tipo",
            ),
        ),
        migrations.RunPython(classify, migrations.RunPython.noop),
    ]
