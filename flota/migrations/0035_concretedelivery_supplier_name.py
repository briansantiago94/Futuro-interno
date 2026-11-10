from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("flota", "0034_notification_movement_actions"),
    ]

    operations = [
        migrations.AddField(
            model_name="concretedelivery",
            name="supplier_name",
            field=models.CharField(blank=True, max_length=160, verbose_name="hormigonera"),
        ),
    ]
