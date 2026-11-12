from django.core.management.base import BaseCommand
from cloud.database_security import apply_postgresql_exposure_hardening


class Command(BaseCommand):
    help = 'Activa RLS y revoca acceso público de tablas PostgreSQL.'

    def handle(self, *args, **options):
        count = apply_postgresql_exposure_hardening()
        self.stdout.write(self.style.SUCCESS(f'Tablas protegidas: {count}'))
