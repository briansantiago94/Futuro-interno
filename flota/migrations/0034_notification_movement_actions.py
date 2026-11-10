from django.db import migrations, models
import django.db.models.deletion


def movement_snapshot(movement):
    vehicle = movement.vehicle

    def iso(value):
        return value.isoformat() if value else ""

    return {
        "movement_id": movement.pk,
        "vehicle": f"{vehicle.name} - {vehicle.identifier}" if vehicle.identifier else vehicle.name,
        "driver_name": movement.driver_name,
        "destination": movement.destination,
        "departure_at": iso(movement.departure_at),
        "return_at": iso(movement.return_at),
        "departure_km": movement.departure_km,
        "return_km": movement.return_km,
        "distance_km": movement.distance_km,
        "notes": movement.notes,
        "delete_reason": movement.delete_reason,
        "created_at": iso(movement.created_at),
        "deleted_at": iso(movement.deleted_at),
        "deleted_by_name": movement.deleted_by_name,
        "last_edited_at": iso(movement.last_edited_at),
        "last_edited_by_name": movement.last_edited_by_name,
    }


def link_existing_notifications(apps, schema_editor):
    Notification = apps.get_model("flota", "Notification")
    Movement = apps.get_model("flota", "Movement")

    deleted_movements = list(
        Movement.objects.filter(is_deleted=True).select_related("vehicle")
    )
    for notification in Notification.objects.filter(
        title="Movimiento borrado",
        movement__isnull=True,
    ):
        candidates = []
        for movement in deleted_movements:
            vehicle = movement.vehicle
            display_name = (
                f"{vehicle.name} - {vehicle.identifier}"
                if vehicle.identifier
                else vehicle.name
            )
            if display_name not in notification.message:
                continue
            if notification.actor_name and movement.deleted_by_name != notification.actor_name:
                continue
            distance = abs(
                (notification.created_at - (movement.deleted_at or movement.updated_at)).total_seconds()
            )
            candidates.append((distance, movement))

        if not candidates:
            continue
        _, movement = min(candidates, key=lambda item: item[0])
        notification.movement_id = movement.pk
        notification.movement_snapshot = movement_snapshot(movement)
        notification.save(update_fields=["movement", "movement_snapshot"])


class Migration(migrations.Migration):
    dependencies = [("flota", "0033_accessentry_exited_at")]

    operations = [
        migrations.AddField(
            model_name="notification",
            name="movement",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="notifications",
                to="flota.movement",
                verbose_name="movimiento relacionado",
            ),
        ),
        migrations.AddField(
            model_name="notification",
            name="movement_snapshot",
            field=models.JSONField(blank=True, default=dict, verbose_name="datos del movimiento"),
        ),
        migrations.AddField(
            model_name="notification",
            name="resolution",
            field=models.CharField(
                blank=True,
                choices=[
                    ("restored", "Restaurado"),
                    ("purged", "Eliminado definitivamente"),
                ],
                max_length=20,
                verbose_name="resolución",
            ),
        ),
        migrations.AddField(
            model_name="notification",
            name="resolved_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="resuelta"),
        ),
        migrations.AddField(
            model_name="notification",
            name="resolved_by_name",
            field=models.CharField(blank=True, max_length=80, verbose_name="resuelta por"),
        ),
        migrations.RunPython(link_existing_notifications, migrations.RunPython.noop),
    ]
