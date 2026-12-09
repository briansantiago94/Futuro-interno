import os
from django.contrib.auth.hashers import identify_hasher, is_password_usable
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from flota.models import AppUser
from flota.permissions import KEYS
from cloud.models import Provision, Configuration

class Command(BaseCommand):
    help = 'Inicializa una sola vez las credenciales web desde hashes de entorno.'

    def add_arguments(self, parser):
        parser.add_argument('--force-passwords', action='store_true', help='Restablece claves desde hashes de entorno explícitos.')

    @transaction.atomic
    def handle(self, *args, **options):
        # La fila compartida serializa dos inicializaciones concurrentes.
        Configuration.objects.get_or_create(pk=1)
        Configuration.objects.select_for_update().get(pk=1)
        from cloud.security import restore_owner_admin
        restore_owner_admin()
        initialized = Provision.objects.filter(pk=1).exists()
        force = options.get('force_passwords', False)
        rescue = os.environ.get('FUTURO_FORCE_RESET_SANTIAGO_PASSWORD') == '1'
        # Una cuenta con la contraseña inicial pública siempre se reemplaza desde los hashes de entorno.
        pending_initial = AppUser.objects.filter(must_change_password=True, name__in=('Garita', 'Santiago', 'Kevin')).exists()
        if initialized and not force and not rescue and not pending_initial:
            self.stdout.write('Administrador reparado; contraseñas conservadas.')
            return
        hashes = {}
        for name in ('Garita', 'Santiago', 'Kevin'):
            existing = AppUser.objects.filter(name__iexact=name).first()
            initial = bool(existing and existing.must_change_password)
            if initialized and rescue and not force and name != 'Santiago' and not initial:
                continue
            if (existing and existing.password_hash and is_password_usable(existing.password_hash)
                    and not initial and not (force or (rescue and name == 'Santiago'))):
                continue
            encoded = os.environ.get(name.upper() + '_PASSWORD_HASH', '')
            if initialized and initial and not encoded and not (force or (rescue and name == 'Santiago')):
                # Sin hash nuevo no se cambia nada; la cuenta sigue sin poder ingresar a la web.
                self.stderr.write(f'{name} conserva la contraseña inicial: definí {name.upper()}_PASSWORD_HASH.')
                continue
            try:
                hasher = identify_hasher(encoded)
                hasher.decode(encoded)
            except (ValueError, TypeError, KeyError, AssertionError):
                raise CommandError('Falta un hash Django válido para ' + name) from None
            hashes[name] = encoded
        for name, encoded in hashes.items():
            user = AppUser.objects.filter(name__iexact=name).first() or AppUser(name=name)
            user.role = AppUser.ROLE_OPERATOR
            user.active = user.requires_password = True
            user.password_hash = encoded
            user.must_change_password = False
            user.permissions = sorted(KEYS)
            user.save()
        # Cualquier perfil histórico adicional requiere una habilitación administrativa explícita.
        Provision.objects.get_or_create(pk=1)
        restore_owner_admin()
        self.stdout.write('Perfiles web inicializados. Las próximas ejecuciones no cambian credenciales.')
