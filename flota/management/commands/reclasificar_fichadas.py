"""Vuelve a clasificar todas las fichadas con las reglas actuales y rehace los días.

No borra fichadas ni correcciones manuales: solo recalcula el tipo (entrada o
salida), las marcas para revisar y los días de asistencia de cada ID.
"""
from django.core.management.base import BaseCommand

from flota.attendance_import import rebuild_attendance_days_for_dni
from flota.models import AttendancePunch


class Command(BaseCommand):
    help = 'Reclasifica todas las fichadas (entrada/salida) y rehace los días de asistencia.'

    def handle(self, *args, **options):
        before = dict(AttendancePunch.objects.values_list('pk', 'punch_type'))
        dnis = sorted(set(AttendancePunch.objects.values_list('dni', flat=True)))
        for dni in dnis:
            rebuild_attendance_days_for_dni(dni)
        after = AttendancePunch.objects.values_list('pk', 'punch_type')
        changed = sum(1 for pk, punch_type in after if before.get(pk) != punch_type)
        review = AttendancePunch.objects.filter(needs_review=True).count()
        self.stdout.write(f'{len(dnis)} IDs recalculados, {len(before)} fichadas: '
                          f'{changed} cambiaron de tipo, {review} quedan para revisar.')
