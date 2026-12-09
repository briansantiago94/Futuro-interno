from django.contrib.auth.hashers import check_password
from django.db import migrations, models

# Contraseña de arranque histórica de 0004/0017. Es pública en el repositorio:
# sólo sirve para entrar una vez en el escritorio y definir una propia.
KNOWN_INITIAL_PASSWORDS = ('1573',)


def mark_owner_and_initial_passwords(apps, schema_editor):
    AppUser = apps.get_model('flota', 'AppUser')
    db = schema_editor.connection.alias
    if not AppUser.objects.using(db).filter(is_owner=True).exists():
        owner = AppUser.objects.using(db).filter(name__iexact='santiago').order_by('pk').first()
        if owner:
            AppUser.objects.using(db).filter(pk=owner.pk).update(is_owner=True)
    for user in AppUser.objects.using(db).exclude(password_hash=''):
        if any(check_password(value, user.password_hash) for value in KNOWN_INITIAL_PASSWORDS):
            AppUser.objects.using(db).filter(pk=user.pk).update(must_change_password=True)


class Migration(migrations.Migration):
    dependencies = [('flota', '0048_fichadorsync')]
    operations = [
        migrations.AddField('appuser', 'is_owner', models.BooleanField(default=False, editable=False, verbose_name='propietario')),
        migrations.AddField('appuser', 'must_change_password', models.BooleanField(default=False, editable=False, verbose_name='debe cambiar la contraseña')),
        migrations.AddField('fichadorsync', 'last_ip', models.GenericIPAddressField(blank=True, null=True)),
        migrations.AddField('fichadorsync', 'skipped_out_of_range', models.PositiveBigIntegerField(default=0)),
        migrations.RunPython(mark_owner_and_initial_passwords, migrations.RunPython.noop),
    ]
