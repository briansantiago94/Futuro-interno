import os
from django.contrib.auth.hashers import identify_hasher, is_password_usable
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from flota.models import AppUser
from flota.permissions import KEYS
from cloud.models import Provision, Configuration

class Command(BaseCommand):
    help = 'Inicializa una sola vez las credenciales web desde hashes de entorno.'

    @transaction.atomic
    def handle(self, *args, **options):
        # La fila compartida serializa dos inicializaciones concurrentes.
        Configuration.objects.get_or_create(pk=1)
        Configuration.objects.select_for_update().get(pk=1)
        if Provision.objects.filter(pk=1).exists():
            self.stdout.write('Ya inicializado: no se modificaron usuarios ni claves.')
            return
        hashes = {}
        for name in ('Garita', 'Santiago', 'Kevin'):
            existing = AppUser.objects.filter(name__iexact=name).first()
            if existing and existing.password_hash and is_password_usable(existing.password_hash):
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
        Provision.objects.create(pk=1)
        self.stdout.write('Perfiles web inicializados. Las próximas ejecuciones no cambian credenciales.')
