from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('flota', '0037_reset_data_keep_users')]
    operations = [migrations.AddField(
        model_name='appuser', name='permissions',
        field=models.JSONField('permisos individuales', null=True, blank=True, default=None),
    )]
