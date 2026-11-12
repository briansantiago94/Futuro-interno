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
        from cloud.security import restore_santiago_admin
        restore_santiago_admin()
        initialized = Provision.objects.filter(pk=1).exists()
        force = options.get('force_passwords', False)
        rescue = os.environ.get('FUTURO_FORCE_RESET_SANTIAGO_PASSWORD') == '1'
        if initialized and not force and not rescue:
            self.stdout.write('Administrador reparado; contraseñas conservadas.')
            return
        hashes = {}
        for name in ('Garita', 'Santiago', 'Kevin'):
            if initialized and rescue and not force and name != 'Santiago':
                continue
            existing = AppUser.objects.filter(name__iexact=name).first()
            if existing and existing.password_hash and is_password_usable(existing.password_hash) and not (force or (rescue and name == 'Santiago')):
                continue
            encoded = os.environ.get(name.upper() + '_PASSWORD_HASH', '')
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
            user.permissions = sorted(KEYS)
            user.save()
        # Cualquier perfil histórico adicional requiere una habilitación administrativa explícita.
        Provision.objects.get_or_create(pk=1)
        restore_santiago_admin()
        self.stdout.write('Perfiles web inicializados. Las próximas ejecuciones no cambian credenciales.')
