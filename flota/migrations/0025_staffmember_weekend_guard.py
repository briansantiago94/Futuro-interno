from django.db import migrations, models


def migrate_legacy_guard_members(apps, schema_editor):
    StaffGroup = apps.get_model("flota", "StaffGroup")
    StaffMember = apps.get_model("flota", "StaffMember")
    legacy_groups = [
        group.pk
        for group in StaffGroup.objects.all()
        if group.name.lower().replace(" ", "") in {"24h", "24hs"}
    ]
    affected = StaffMember.objects.filter(group_id__in=legacy_groups)
    affected_dnis = list(affected.values_list("dni", flat=True))
    affected.update(weekend_guard=True, group=None)
    StaffMember.objects.filter(work_schedule="weekend_guard").update(
        weekend_guard=True,
        work_schedule="morning",
    )

    # Recalcula los históricos para que las guardias previas cierren a las 06:00.
    from flota.attendance_import import rebuild_attendance_days_for_dni

    for dni in affected_dnis:
        rebuild_attendance_days_for_dni(dni)


def reverse_migration(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("flota", "0024_staffmember_work_schedule")]

    operations = [
        migrations.AddField(
            model_name="staffmember",
            name="weekend_guard",
            field=models.BooleanField(default=False, verbose_name="guardia 24 hs"),
        ),
        migrations.RunPython(migrate_legacy_guard_members, reverse_migration),
    ]
