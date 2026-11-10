from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('flota', '0046_movement_multiple_names')]
    operations = [migrations.AddIndex(
        model_name='attendanceday',
        index=models.Index(fields=['staff_member', 'work_date'], name='flota_att_staff_date_idx'),
    )]
