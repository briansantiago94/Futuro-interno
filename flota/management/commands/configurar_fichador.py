"""Provision/rotate a machine token without exposing it in terminal history."""
import hashlib
import os
from pathlib import Path
import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from flota.models import FichadorSync


class Command(BaseCommand):
    help = 'Genera una clave de fichador en un archivo privado nuevo; guarda solo SHA256 en la base.'

    def add_arguments(self, parser):
        parser.add_argument('--key-file', required=True)

    def handle(self, *args, **options):
        path = Path(options['key_file'])
        token = secrets.token_urlsafe(48)
        try:
            # Exclusive creation avoids overwriting the only copy of an active key.
            with path.open('x', encoding='utf-8') as output:
                output.write(token + '\n')
            os.chmod(path, 0o600)
            with transaction.atomic():
                state, _ = FichadorSync.objects.get_or_create(pk=1)
                state.token_digest = hashlib.sha256(token.encode()).hexdigest()
                state.save(update_fields=['token_digest'])
        except Exception as exc:
            raise CommandError('No se pudo configurar. Revisar archivo privado y conexión; la clave no se muestra.') from exc
        self.stdout.write('Fichador configurado; clave guardada únicamente en el archivo privado indicado.')
