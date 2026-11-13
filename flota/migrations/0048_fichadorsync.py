from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('flota', '0047_attendance_staff_date_index')]
    operations = [migrations.CreateModel(name='FichadorSync', fields=[
        ('id', models.PositiveSmallIntegerField(primary_key=True, default=1, serialize=False, editable=False)),
        ('token_digest', models.CharField(max_length=64, blank=True, default='')),
        ('last_success', models.DateTimeField(null=True)),
        ('last_punch', models.DateTimeField(null=True)),
        ('parsed', models.PositiveIntegerField(default=0)),
        ('imported', models.PositiveIntegerField(default=0)),
        ('duplicates', models.PositiveIntegerField(default=0)),
        ('total_imported', models.PositiveBigIntegerField(default=0)),
    ])]
