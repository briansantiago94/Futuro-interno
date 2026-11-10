"""Limpieza controlada del historial operativo antes de una puesta en producción."""

from django.core.files.storage import default_storage
from django.db import transaction

from flota.models import (
    AccessEntry, AttendanceDay, AttendanceImport, AttendancePunch, ConcreteDelivery,
    FrequentDriver, Movement, SpreadsheetArchive, StaffGroup, StaffMember, Vehicle, WorkSite,
    Supplier, SupplierDelivery,
)


def clear_operational_history(*, include_concrete=True):
    """Borra sólo historial operativo; conserva los catálogos y los ID del personal."""
    file_names = list(
        AttendanceImport.objects.exclude(file="").values_list("file", flat=True)
    )

    with transaction.atomic():
        AttendanceDay.objects.all().delete()
        AttendancePunch.objects.all().delete()
        AttendanceImport.objects.all().delete()
        Movement.objects.all().delete()
        AccessEntry.objects.all().delete()
        if include_concrete:
            ConcreteDelivery.objects.all().delete()
            SupplierDelivery.objects.all().delete()

    for file_name in file_names:
        try:
            default_storage.delete(file_name)
        except Exception:
            # El historial ya fue eliminado. Un archivo residual no debe impedir
            # iniciar la aplicación ni afectar los catálogos conservados.
            pass


def clear_all_managed_data():
    """Borra los datos operativos y catálogos; mantiene usuarios y configuración local."""
    archive_files = list(SpreadsheetArchive.objects.exclude(file="").values_list("file", flat=True))
    clear_operational_history(include_concrete=False)
    with transaction.atomic():
        ConcreteDelivery.objects.all().delete()
        SupplierDelivery.objects.all().delete()
        Supplier.objects.all().delete()
        SpreadsheetArchive.objects.all().delete()
        StaffMember.objects.all().delete()
        StaffGroup.objects.all().delete()
        FrequentDriver.objects.all().delete()
        WorkSite.objects.all().delete()
        Vehicle.objects.all().delete()
    for file_name in archive_files:
        try:
            default_storage.delete(file_name)
        except Exception:
            pass
