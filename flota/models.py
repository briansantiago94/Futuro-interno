from .constants import MONTHS
from pathlib import Path
import uuid
import logging
from django.conf import settings

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.contrib.auth.hashers import check_password, make_password
from django.utils.text import get_valid_filename
from django.utils import timezone
from django.utils.functional import cached_property


def spreadsheet_upload_path(instance, filename):
    safe_name = get_valid_filename(filename)
    date_folder = timezone.now().strftime("excel/%Y/%m")
    return f"{date_folder}/{safe_name}"


def user_photo_upload_path(instance, filename):
    safe_name = get_valid_filename(filename)
    user_folder = get_valid_filename(instance.name or "usuario").lower()
    return f"usuarios/{user_folder}/{safe_name}"


def attendance_upload_path(instance, filename):
    safe_name = get_valid_filename(filename)
    date_folder = timezone.now().strftime("asistencia/%Y/%m")
    return f"{date_folder}/{safe_name}"


class AppUser(models.Model):
    ROLE_OPERATOR = "operator"
    ROLE_ADMIN = "admin"
    ROLE_CHOICES = [
        (ROLE_OPERATOR, "Operador"),
        (ROLE_ADMIN, "Administrador"),
    ]

    name = models.CharField("nombre", max_length=80, unique=True)
    role = models.CharField("rol", max_length=20, choices=ROLE_CHOICES)
    requires_password = models.BooleanField("requiere contraseña", default=True)
    password_hash = models.CharField("contraseña", max_length=128, blank=True)
    photo = models.FileField(
        "foto",
        upload_to=user_photo_upload_path,
        blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
    )
    active = models.BooleanField("activo", default=True)
    permissions = models.JSONField("permisos individuales", null=True, blank=True, default=None)
    web_access_enabled = models.BooleanField("acceso web habilitado", default=False)
    session_version = models.UUIDField(default=uuid.uuid4, editable=False)
    mfa_secret = models.TextField(blank=True, editable=False)
    mfa_last_counter = models.BigIntegerField(default=-1, editable=False)
    # Identidad del propietario anclada a la fila, nunca al nombre visible.
    is_owner = models.BooleanField("propietario", default=False, editable=False)
    # Contraseña inicial conocida: sólo habilita a definir una nueva.
    must_change_password = models.BooleanField("debe cambiar la contraseña", default=False, editable=False)

    OWNER_BOOTSTRAP_NAME = 'santiago'

    def save(self, *args, **kwargs):
        sensitive = ('password_hash', 'active', 'requires_password', 'web_access_enabled', 'role', 'permissions', 'mfa_secret')
        old = type(self).objects.filter(pk=self.pk).values(*sensitive, 'name', 'is_owner').first() if self.pk else None
        if old:
            # El indicador de propietario no se cambia desde formularios ni importaciones.
            self.is_owner = old['is_owner']
        elif (self.name.casefold() == self.OWNER_BOOTSTRAP_NAME
              and not type(self).objects.filter(is_owner=True).exists()):
            # Sólo la primera alta, sin propietario previo, puede reclamar la propiedad.
            self.is_owner = True
        protected = getattr(settings, 'CLOUD_MODE', False) and self.is_owner
        if protected:
            if old:
                self.name = old['name']
            self.role, self.active, self.requires_password = self.ROLE_ADMIN, True, True
            self.permissions, self.web_access_enabled = None, True
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'name', 'role', 'active', 'requires_password', 'permissions', 'web_access_enabled'}
        if kwargs.get('update_fields') is not None and 'password_hash' in kwargs['update_fields']:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'must_change_password'}
        fields = kwargs.get('update_fields')
        checked = sensitive if fields is None else [name for name in sensitive if name in fields]
        if old and any(old[name] != getattr(self, name) for name in checked):
            self.session_version = uuid.uuid4()
            # Columnas históricas conservadas para compatibilidad de las bases existentes.
            if any(old[name] != getattr(self, name) for name in checked if name in ('password_hash', 'requires_password')):
                self.web_access_enabled = False
            if fields is not None:
                kwargs['update_fields'] = set(fields) | {'session_version', 'web_access_enabled'}
        if protected:
            self.web_access_enabled = True
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["id"]
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    @property
    def can_manage_all(self):
        return self.role == self.ROLE_ADMIN

    @property
    def can_open_menus(self):
        return self.can_manage_all or self.permissions is not None

    @property
    def display_name(self):
        return self.name

    @cached_property
    def photo_url(self):
        """Una foto opcional ausente nunca bloquea el ingreso ni la navegación."""
        if not self.photo:
            return ''
        try:
            return self.photo.url
        except Exception as error:
            # No registrar URLs firmadas ni credenciales de almacenamiento.
            logging.getLogger(__name__).warning('Foto no disponible para usuario %s (%s)', self.pk, type(error).__name__)
            return ''

    @property
    def initials(self):
        words = [word for word in self.name.split() if word]
        if not words:
            return "U"
        return "".join(word[0] for word in words[:2]).upper()

    @property
    def unread_notification_count(self):
        return self.notifications.filter(read_at__isnull=True).count()

    @property
    def recent_notifications(self):
        """Las últimas 5, para el pop-up de la campanita."""
        return list(self.notifications.select_related("movement").order_by("-created_at", "-pk")[:5])

    def set_password(self, raw_password):
        self.password_hash = make_password(raw_password)
        self.must_change_password = False

    def check_password(self, raw_password):
        if not self.requires_password:
            return True
        if not self.password_hash:
            return False
        return check_password(raw_password, self.password_hash)

    def __str__(self):
        return self.name


class LoginAttempt(models.Model):
    user = models.ForeignKey(
        AppUser,
        on_delete=models.CASCADE,
        related_name="login_attempts",
        null=True,
        blank=True,
    )
    user_name = models.CharField("usuario", max_length=80, blank=True)
    remote_addr = models.CharField("ip", max_length=64, blank=True)
    success = models.BooleanField("correcto", default=False)
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "remote_addr", "success", "created_at"],
                name="flota_login_attempt_idx",
            ),
        ]
        verbose_name = "intento de ingreso"
        verbose_name_plural = "intentos de ingreso"

    def __str__(self):
        status = "correcto" if self.success else "incorrecto"
        return f"{self.user_name or 'Usuario'} - {status}"


class Vehicle(models.Model):
    KIND_TRUCK = "camion"
    KIND_PICKUP = "camioneta"
    KIND_CAR = "auto"
    KIND_MACHINE = "maquina"
    KIND_MOTORCYCLE = "moto"
    KIND_CHOICES = [
        (KIND_TRUCK, "Camión"),
        (KIND_PICKUP, "Camioneta"),
        (KIND_CAR, "Auto"),
        (KIND_MACHINE, "Máquina"),
        (KIND_MOTORCYCLE, "Moto"),
    ]

    name = models.CharField("nombre", max_length=80)
    kind = models.CharField(
        "tipo",
        max_length=12,
        choices=KIND_CHOICES,
        blank=True,
        default="",
        help_text="Define el dibujo que se muestra en Portería, salidas e historial.",
    )
    identifier = models.CharField(
        "patente o identificador",
        max_length=32,
        blank=True,
        help_text="Opcional. Ejemplo: AA033OY o VIAL2216.",
    )
    tracks_mileage = models.BooleanField("controla kilometraje", default=True)
    uses_estimated_distance = models.BooleanField("usa recorrido estimado", default=False)
    active = models.BooleanField("activo", default=True)
    current_km = models.PositiveIntegerField(
        "último kilometraje registrado",
        null=True,
        blank=True,
        editable=False,
    )
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["identifier"],
                condition=~Q(identifier=""),
                name="unique_vehicle_identifier_when_present",
            )
        ]
        verbose_name = "vehículo"
        verbose_name_plural = "vehículos"

    def save(self, *args, **kwargs):
        self.name = self.name.strip().upper()
        self.identifier = self.identifier.strip().upper()
        if not self.tracks_mileage:
            self.uses_estimated_distance = False
        super().save(*args, **kwargs)

    @property
    def uses_odometer(self):
        return self.tracks_mileage and not self.uses_estimated_distance

    @property
    def display_name(self):
        if self.identifier:
            return f"{self.name} - {self.identifier}"
        return self.name

    def __str__(self):
        return self.display_name


class VehicleKmAdjustment(models.Model):
    """Corrección del KM (u horas, en máquinas) sin salida ni entrada: por ejemplo, un
    uso interno que Portería no controla. Cuenta como una lectura más del odómetro."""

    vehicle = models.ForeignKey(Vehicle, verbose_name="vehículo", on_delete=models.CASCADE, related_name="km_adjustments")
    km = models.PositiveIntegerField("KM u horas")
    previous_km = models.PositiveIntegerField("valor anterior", null=True, blank=True)
    adjusted_at = models.DateTimeField("fecha", default=timezone.now)
    user_name = models.CharField("usuario", max_length=120, blank=True)
    note = models.CharField("motivo", max_length=120, blank=True)

    class Meta:
        ordering = ["-adjusted_at", "-pk"]
        verbose_name = "corrección de KM"
        verbose_name_plural = "correcciones de KM"

    def __str__(self):
        return f"{self.vehicle} · {self.km}"


class FrequentDriver(models.Model):
    name = models.CharField("nombre", max_length=120, unique=True)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "chofer habitual"
        verbose_name_plural = "choferes habituales"

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class WorkSite(models.Model):
    name = models.CharField("nombre", max_length=160, unique=True)
    active = models.BooleanField("activo", default=True)
    toll_vehicles = models.ManyToManyField(
        Vehicle,
        verbose_name="patentes que pagan peaje",
        related_name="toll_worksites",
        blank=True,
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "obra habitual"
        verbose_name_plural = "obras habituales"

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


def worksite_match_key(value):
    """Nombre comparable de obra: sin espacios sobrantes ni diferencias de mayúsculas."""
    return " ".join(str(value or "").split()).casefold()


def toll_worksite_for(vehicle, destination):
    """Obra cuyo nombre coincide con el destino y en la que esa patente paga peaje."""
    keys = {worksite_match_key(item) for item in str(destination or "").splitlines() if item.strip()}
    if not keys or not getattr(vehicle, "pk", None):
        return None
    for worksite in vehicle.toll_worksites.order_by("name"):
        if worksite_match_key(worksite.name) in keys:
            return worksite
    return None


class StaffGroup(models.Model):
    name = models.CharField("nombre", max_length=120, unique=True)
    active = models.BooleanField("activo", default=True)
    notes = models.TextField("observación", blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "grupo de personal"
        verbose_name_plural = "grupos de personal"

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class StaffMember(models.Model):
    dni = models.CharField("ID fichador", max_length=12, unique=True)
    document_number = models.CharField("DNI real", max_length=12, blank=True, db_index=True)
    full_name = models.CharField("nombre y apellido", max_length=160)
    group = models.ForeignKey(
        StaffGroup,
        verbose_name="grupo",
        related_name="members",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    active = models.BooleanField("activo", default=True)
    SCHEDULE_MORNING = "morning"
    SCHEDULE_AFTERNOON = "afternoon"
    SCHEDULE_NIGHT_0710 = "night_0710"
    SCHEDULE_NIGHT_0720 = "night_0720"
    SCHEDULE_CHOICES = [
        (SCHEDULE_MORNING, "Mañana (07:30 a 16:00)"),
        (SCHEDULE_AFTERNOON, "Tarde (16:00 a 22:00)"),
        (SCHEDULE_NIGHT_0710, "Noche (22:00 a 07:10)"),
        (SCHEDULE_NIGHT_0720, "Noche (22:00 a 07:20)"),
    ]
    work_schedule = models.CharField("jornada asignada", max_length=20, choices=SCHEDULE_CHOICES, default=SCHEDULE_MORNING)
    weekend_guard = models.BooleanField("guardia 24 hs", default=False)
    notes = models.TextField("observación", blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["full_name"]
        verbose_name = "personal"
        verbose_name_plural = "personal"

    def save(self, *args, **kwargs):
        self.dni = "".join(char for char in self.dni if char.isdigit())
        self.document_number = "".join(char for char in self.document_number if char.isdigit())
        if not self.document_number and 7 <= len(self.dni) <= 9:
            self.document_number = self.dni
        self.full_name = self.full_name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.full_name} - {self.dni}"


class AttendanceImport(models.Model):
    original_name = models.CharField("nombre original", max_length=255)
    file = models.FileField("archivo", upload_to=attendance_upload_path)
    file_size = models.PositiveIntegerField("tamaño en bytes", default=0)
    content_hash = models.CharField("huella del archivo", max_length=64, blank=True, db_index=True)
    imported_by_name = models.CharField("usuario", max_length=80, blank=True)
    fallback_date = models.DateField("fecha usada si falta en el archivo", null=True, blank=True)
    notes = models.TextField("notas", blank=True)
    total_lines = models.PositiveIntegerField("líneas leídas", default=0)
    imported_punches = models.PositiveIntegerField("fichadas nuevas", default=0)
    duplicate_punches = models.PositiveIntegerField("fichadas ya existentes", default=0)
    skipped_lines = models.PositiveIntegerField("líneas ignoradas", default=0)
    unknown_people = models.PositiveIntegerField("ID sin cargar", default=0)
    uploaded_at = models.DateTimeField("subido", auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = "importación de asistencia"
        verbose_name_plural = "importaciones de asistencia"

    def __str__(self):
        return self.original_name

    @property
    def parsed_punches(self):
        return self.imported_punches + self.duplicate_punches


class FichadorSync(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    token_digest = models.CharField(max_length=64, blank=True, default='')
    last_success = models.DateTimeField(null=True)
    last_punch = models.DateTimeField(null=True)
    parsed = models.PositiveIntegerField(default=0)
    imported = models.PositiveIntegerField(default=0)
    duplicates = models.PositiveIntegerField(default=0)
    total_imported = models.PositiveBigIntegerField(default=0)
    last_ip = models.GenericIPAddressField(null=True, blank=True)
    skipped_out_of_range = models.PositiveBigIntegerField(default=0)
    # Señal periódica de la PC del reloj ("sigo funcionando"), aunque no haya fichadas nuevas.
    last_heartbeat = models.DateTimeField(null=True, blank=True)
    clock_ok = models.BooleanField(default=True, db_default=True)
    pending_events = models.PositiveIntegerField(default=0, db_default=0)
    # Avisos de problema ya enviados, para no repetirlos hasta que se resuelvan.
    alerts = models.JSONField(default=dict, db_default={}, blank=True)


class AttendancePunch(models.Model):
    ENTRY = "entry"
    EXIT = "exit"
    UNKNOWN = "unknown"
    PUNCH_TYPE_CHOICES = [
        (ENTRY, "Entrada"),
        (EXIT, "Salida"),
        (UNKNOWN, "Revisar"),
    ]
    DEVICE_STATE_CHOICES = [
        (ENTRY, "Entrada"),
        (EXIT, "Salida"),
    ]
    MANUAL_IGNORE = "ignore"
    MANUAL_TYPE_CHOICES = [
        (ENTRY, "Entrada"),
        (EXIT, "Salida"),
        (MANUAL_IGNORE, "Ignorar"),
    ]

    staff_member = models.ForeignKey(
        StaffMember,
        verbose_name="personal",
        related_name="punches",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    dni = models.CharField("ID fichador", max_length=12)
    punched_at = models.DateTimeField("fecha y hora")
    punch_type = models.CharField("tipo", max_length=12, choices=PUNCH_TYPE_CHOICES)
    source_import = models.ForeignKey(
        AttendanceImport,
        verbose_name="importación",
        related_name="punches",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    source_line = models.PositiveIntegerField("línea origen", null=True, blank=True)
    raw_line = models.TextField("línea original", blank=True)
    # Botón que la persona apretó en el reloj, si llegó. Es una pista más para
    # clasificar, no la regla: si contradice el orden y el horario se corrige.
    device_state = models.CharField(
        "botón del reloj", max_length=12, choices=DEVICE_STATE_CHOICES, blank=True, default="", db_default=""
    )
    # Corrección hecha por un encargado. Manda sobre cualquier otra señal y
    # se conserva al recalcular.
    manual_type = models.CharField(
        "corrección manual", max_length=12, choices=MANUAL_TYPE_CHOICES, blank=True, default="", db_default=""
    )
    manual_by_name = models.CharField("corregida por", max_length=150, blank=True, default="", db_default="")
    manual_at = models.DateTimeField("corregida el", null=True, blank=True)
    # Resultado de la última clasificación automática.
    classification_note = models.CharField("detalle", max_length=200, blank=True, default="", db_default="")
    needs_review = models.BooleanField("para revisar", default=False, db_default=False)
    created_at = models.DateTimeField("creado", auto_now_add=True)

    class Meta:
        ordering = ["-punched_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["dni", "punched_at"],
                name="unique_attendance_punch_per_dni_datetime",
            )
        ]
        verbose_name = "fichada"
        verbose_name_plural = "fichadas"

    @property
    def type_label(self):
        return dict(self.PUNCH_TYPE_CHOICES).get(self.punch_type, "Revisar")

    @property
    def detail_label(self):
        """Tipo para mostrar: distingue repetidas e ignoradas de las que hay que revisar."""
        if self.punch_type == self.UNKNOWN:
            if self.manual_type == self.MANUAL_IGNORE:
                return "Ignorada"
            if self.classification_note.startswith("Fichada repetida"):
                return "Repetida"
        return self.type_label

    @property
    def button_corrected(self):
        """El sistema tomó la fichada al revés del botón apretado en el reloj."""
        return self.classification_note.startswith("Se apretó")

    def save(self, *args, **kwargs):
        self.dni = "".join(char for char in self.dni if char.isdigit())
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.dni} - {self.punched_at:%d/%m/%Y %H:%M}"


class DeletedPunch(models.Model):
    """Fichada borrada a mano. Sólo guarda persona y momento: si la PC del reloj o un DAT
    la vuelven a mandar, se descarta en lugar de cargarla otra vez."""
    dni = models.CharField("ID fichador", max_length=12)
    punched_at = models.DateTimeField("fecha y hora")
    deleted_by_name = models.CharField("borrada por", max_length=150, blank=True, default="")
    deleted_at = models.DateTimeField("borrada el", auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["dni", "punched_at"], name="unique_deleted_punch")]
        verbose_name = "fichada borrada"
        verbose_name_plural = "fichadas borradas"

    def __str__(self):
        return f"{self.dni} - {self.punched_at:%d/%m/%Y %H:%M} (borrada)"


class AttendanceDay(models.Model):
    COMPLETE = "complete"
    MISSING_ENTRY = "missing_entry"
    MISSING_EXIT = "missing_exit"
    UNKNOWN_PERSON = "unknown_person"
    REVIEW = "review"
    STATUS_CHOICES = [
        (COMPLETE, "Completo"),
        (MISSING_ENTRY, "Falta entrada"),
        (MISSING_EXIT, "Falta salida"),
        (UNKNOWN_PERSON, "ID sin cargar"),
        (REVIEW, "Revisar"),
    ]

    staff_member = models.ForeignKey(
        StaffMember,
        verbose_name="personal",
        related_name="attendance_days",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    dni = models.CharField("ID fichador", max_length=12)
    name_snapshot = models.CharField("nombre", max_length=160, blank=True)
    work_date = models.DateField("día")
    entry_at = models.DateTimeField("entrada", null=True, blank=True)
    exit_at = models.DateTimeField("salida", null=True, blank=True)
    status = models.CharField("estado", max_length=20, choices=STATUS_CHOICES)
    notes = models.TextField("observación", blank=True)
    latest_import = models.ForeignKey(
        AttendanceImport,
        verbose_name="última importación",
        related_name="attendance_days",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["-work_date", "name_snapshot", "dni"]
        indexes = [models.Index(fields=["work_date"], name="flota_attendance_date_idx"),
                   models.Index(fields=["staff_member", "work_date"], name="flota_att_staff_date_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["dni", "work_date"],
                name="unique_attendance_day_per_dni_date",
            )
        ]
        verbose_name = "día de asistencia"
        verbose_name_plural = "días de asistencia"

    @property
    def display_name(self):
        return self.name_snapshot or "ID sin cargar"

    @property
    def worked_minutes(self):
        if not self.entry_at or not self.exit_at or self.exit_at < self.entry_at:
            return None
        return int((self.exit_at - self.entry_at).total_seconds() // 60)

    @property
    def worked_label(self):
        minutes = self.worked_minutes
        if minutes is None:
            return "-"
        hours, rest = divmod(minutes, 60)
        return f"{hours} h {rest:02d} min"

    @property
    def exit_was_estimated(self):
        return "salida estimada" in (self.notes or "").lower()

    @property
    def status_label(self):
        return dict(self.STATUS_CHOICES).get(self.status, "Revisar")

    def save(self, *args, **kwargs):
        self.dni = "".join(char for char in self.dni if char.isdigit())
        self.name_snapshot = self.name_snapshot.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.display_name} - {self.work_date:%d/%m/%Y}"


class VehicleAlias(models.Model):
    vehicle = models.ForeignKey(
        Vehicle,
        verbose_name="vehículo",
        related_name="aliases",
        on_delete=models.CASCADE,
    )
    alias = models.CharField("alias", max_length=120, unique=True)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ["alias"]
        verbose_name = "alias de vehículo"
        verbose_name_plural = "alias de vehículos"

    def save(self, *args, **kwargs):
        self.alias = self.alias.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.alias} -> {self.vehicle.display_name}"


class MovementQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_deleted=False)

    def deleted(self):
        return self.filter(is_deleted=True)

    def open(self):
        return self.active().filter(return_at__isnull=True)

    def closed(self):
        return self.active().filter(return_at__isnull=False)

    def overlapping(self, start, end):
        return self.active().filter(departure_at__lt=end).filter(
            Q(return_at__gte=start) | Q(return_at__isnull=True)
        )


class Movement(models.Model):
    vehicle = models.ForeignKey(
        Vehicle,
        verbose_name="vehículo",
        related_name="movements",
        on_delete=models.PROTECT,
    )
    driver_name = models.TextField("conductor")
    departure_at = models.DateTimeField("fecha y hora de salida", default=timezone.now)
    return_at = models.DateTimeField("fecha y hora de entrada", null=True, blank=True)
    time_is_uncertain = models.BooleanField("horario incierto", default=False)
    departure_km = models.PositiveIntegerField("KM de salida", null=True, blank=True)
    return_km = models.PositiveIntegerField("KM de entrada", null=True, blank=True)
    distance_km = models.PositiveIntegerField(
        "KM recorridos",
        null=True,
        blank=True,
        editable=False,
    )
    distance_is_estimated = models.BooleanField("recorrido estimado", default=False)
    destination = models.TextField("obra/destino", blank=True)
    is_toll = models.BooleanField("incluye peaje", default=False)
    toll_load = models.CharField("carga del peaje", max_length=240, blank=True)
    has_trash = models.BooleanField(
        "con basura",
        default=False,
        db_default=False,
        help_text="El vehículo llevó o trajo basura en este viaje.",
    )
    notes = models.TextField("observación", blank=True)
    loaded_offline = models.BooleanField(
        "cargado sin conexión",
        default=False,
        db_default=False,
        help_text="La salida o la entrada se registró sin internet y se envió al volver la conexión.",
    )
    source_archive = models.ForeignKey(
        "SpreadsheetArchive",
        verbose_name="archivo origen",
        related_name="imported_movements",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    source_sheet = models.CharField("hoja origen", max_length=80, blank=True)
    source_row = models.PositiveIntegerField("fila origen", null=True, blank=True)
    source_vehicle_text = models.CharField("vehículo escrito en Excel", max_length=160, blank=True)
    source_match_status = models.CharField("coincidencia", max_length=20, blank=True)
    import_fingerprint = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    is_deleted = models.BooleanField("borrado", default=False)
    deleted_at = models.DateTimeField("fecha de borrado", null=True, blank=True)
    deleted_by_name = models.CharField("borrado por", max_length=80, blank=True)
    delete_reason = models.TextField("motivo de borrado", blank=True)
    last_edited_at = models.DateTimeField("Última edición", null=True, blank=True)
    last_edited_by_name = models.CharField("editado por", max_length=80, blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    objects = MovementQuerySet.as_manager()

    class Meta:
        ordering = ["-departure_at"]
        indexes = [models.Index(fields=["-departure_at"], name="flota_movement_departure_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["vehicle"],
                condition=Q(return_at__isnull=True, is_deleted=False),
                name="one_open_movement_per_vehicle",
            ),
            models.UniqueConstraint(
                fields=["source_archive", "source_sheet", "source_row"],
                condition=Q(source_archive__isnull=False),
                name="unique_imported_movement_source_row",
            ),
        ]
        verbose_name = "movimiento"
        verbose_name_plural = "movimientos"

    @property
    def is_open(self):
        return not self.is_deleted and self.return_at is None

    @property
    def status_label(self):
        if self.is_deleted:
            return "Borrado"
        return "Abierto" if self.is_open else "Finalizado"

    @property
    def remittance_label(self):
        """Remitos listos para tablas y exportaciones, sin dejar una celda vacía."""
        values = [remittance.number for remittance in self.remittances.all()]
        return ", ".join(values) if values else "S/R"

    def clean(self):
        errors = {}
        if self.return_at and self.return_at < self.departure_at:
            errors["return_at"] = "La entrada no puede ser anterior a la salida."

        if self.vehicle_id and self.vehicle.tracks_mileage and self.vehicle.uses_estimated_distance:
            if (
                self.return_at
                and self.return_km is None
                and not (self.source_archive_id and self.distance_km is not None)
            ):
                errors["return_km"] = "Registrá los KM recorridos estimados."
        elif self.vehicle_id and self.vehicle.tracks_mileage:
            if self.departure_km is None:
                errors["departure_km"] = "Este vehículo controla KM. Registrá el KM de salida."
            if self.return_at and self.return_km is None:
                errors["return_km"] = "Este vehículo controla KM. Registrá el KM de entrada."
            if (
                self.departure_km is not None
                and self.return_km is not None
                and self.return_km < self.departure_km
            ):
                errors["return_km"] = "El KM de entrada no puede ser menor al KM de salida."

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.driver_name = self.driver_name.strip()
        self.destination = self.destination.strip()
        self.toll_load = self.toll_load.strip()
        if not self.is_toll:
            self.toll_load = ""
        if self.vehicle_id and self.vehicle.tracks_mileage and self.vehicle.uses_estimated_distance:
            self.distance_is_estimated = True
            if self.return_at and self.return_km is not None:
                self.distance_km = self.return_km
            elif not self.source_archive_id:
                self.distance_km = None
        elif self.return_at and self.departure_km is not None and self.return_km is not None:
            self.distance_is_estimated = False
            self.distance_km = self.return_km - self.departure_km
        elif not self.source_archive_id:
            self.distance_is_estimated = False
            self.distance_km = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.vehicle.display_name} - {self.departure_at:%d/%m/%Y %H:%M}"


class MovementRemittance(models.Model):
    movement = models.ForeignKey(
        Movement,
        verbose_name="movimiento",
        related_name="remittances",
        on_delete=models.CASCADE,
    )
    number = models.CharField("remito", max_length=80)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["movement", "number"],
                name="unique_remittance_per_movement",
            )
        ]
        verbose_name = "remito"
        verbose_name_plural = "remitos"

    def save(self, *args, **kwargs):
        self.number = self.number.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.number


class ConcreteDelivery(models.Model):
    """Ingreso de un camión de hormigón, independiente de los vehículos propios."""

    supplier_name = models.CharField("hormigonera", max_length=160, blank=True)
    remittance_number = models.CharField("número de remito", max_length=80)
    cubic_meters = models.DecimalField("m³ de hormigón", max_digits=8, decimal_places=2)
    destination = models.CharField("obra/destino", max_length=160)
    entered_at = models.DateTimeField("hora de entrada", default=timezone.now)
    exited_at = models.DateTimeField("hora de salida", null=True, blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["-entered_at", "-id"]
        indexes = [models.Index(fields=["entered_at"], name="flota_concrete_entered_idx")]
        verbose_name = "ingreso de hormigón"
        verbose_name_plural = "ingresos de hormigón"

    def clean(self):
        if self.exited_at and self.exited_at < self.entered_at:
            raise ValidationError({"exited_at": "La salida no puede ser anterior a la entrada."})

    def save(self, *args, **kwargs):
        self.supplier_name = self.supplier_name.strip()
        self.remittance_number = self.remittance_number.strip().upper()
        self.destination = self.destination.strip()
        super().save(*args, **kwargs)


class Supplier(models.Model):
    name = models.CharField("nombre", max_length=160, unique=True)
    active = models.BooleanField("activo", default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "proveedor habitual"
        verbose_name_plural = "proveedores habituales"

    def save(self, *args, **kwargs):
        self.name = " ".join(self.name.split())
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class SupplierDelivery(models.Model):
    # El nombre es una copia histórica: borrar el catálogo no borra movimientos.
    supplier_name = models.CharField("proveedor", max_length=160)
    remittance_number = models.CharField("remito", max_length=80)
    merchandise = models.TextField("mercadería")
    entered_at = models.DateTimeField("hora de ingreso", default=timezone.now)
    exited_at = models.DateTimeField("hora de salida", null=True, blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["-entered_at", "-id"]
        indexes = [models.Index(fields=["entered_at"], name="flota_supplier_entered_idx")]
        verbose_name = "movimiento de proveedor"
        verbose_name_plural = "movimientos de proveedores"

    def clean(self):
        if self.exited_at and self.entered_at and self.exited_at < self.entered_at:
            raise ValidationError({"exited_at": "La salida no puede ser anterior al ingreso."})

    def save(self, *args, **kwargs):
        self.supplier_name = " ".join(self.supplier_name.split())
        self.remittance_number = self.remittance_number.strip().upper()
        self.merchandise = self.merchandise.strip()
        super().save(*args, **kwargs)


class AccessEntry(models.Model):
    entered_at = models.DateTimeField("fecha y hora de entrada", default=timezone.now)
    exited_at = models.DateTimeField("fecha y hora de salida", null=True, blank=True)
    driver_name = models.CharField("conductor", max_length=255)
    vehicle_text = models.CharField("vehículo", max_length=255)
    notes = models.TextField("observación", blank=True)
    created_by_name = models.CharField("usuario", max_length=80, blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        ordering = ["-entered_at"]
        indexes = [models.Index(fields=["-entered_at"], name="flota_access_entered_idx")]
        verbose_name = "entrada de acceso"
        verbose_name_plural = "entradas de acceso"

    def save(self, *args, **kwargs):
        self.driver_name = self.driver_name.strip()
        self.vehicle_text = self.vehicle_text.strip().upper()
        super().save(*args, **kwargs)

    @property
    def is_open(self):
        return self.exited_at is None

    def clean(self):
        if self.exited_at and self.exited_at < self.entered_at:
            raise ValidationError({"exited_at": "La salida no puede ser anterior a la entrada."})

    def __str__(self):
        return f"{self.vehicle_text} - {self.entered_at:%d/%m/%Y %H:%M}"


class Notification(models.Model):
    RESOLUTION_RESTORED = "restored"
    RESOLUTION_PURGED = "purged"
    RESOLUTION_CHOICES = [
        (RESOLUTION_RESTORED, "Restaurado"),
        (RESOLUTION_PURGED, "Eliminado definitivamente"),
    ]

    recipient = models.ForeignKey(
        AppUser,
        verbose_name="destinatario",
        related_name="notifications",
        on_delete=models.CASCADE,
    )
    actor_name = models.CharField("usuario", max_length=80, blank=True)
    title = models.CharField("título", max_length=160)
    message = models.TextField("mensaje")
    url = models.CharField("enlace", max_length=255, blank=True)
    movement = models.ForeignKey(
        Movement,
        verbose_name="movimiento relacionado",
        related_name="notifications",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    movement_snapshot = models.JSONField("datos del movimiento", default=dict, blank=True)
    resolution = models.CharField(
        "resolución",
        max_length=20,
        choices=RESOLUTION_CHOICES,
        blank=True,
    )
    resolved_at = models.DateTimeField("resuelta", null=True, blank=True)
    resolved_by_name = models.CharField("resuelta por", max_length=80, blank=True)
    read_at = models.DateTimeField("leída", null=True, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "notificación"
        verbose_name_plural = "notificaciones"

    @property
    def is_read(self):
        return self.read_at is not None

    @property
    def age_label(self):
        from django.utils.timesince import timesince
        if (timezone.now() - self.created_at).total_seconds() < 60:
            return "Recién"
        return f"Hace {timesince(self.created_at, depth=1)}"

    @property
    def icon_name(self):
        """Ícono del pop-up según el tipo de aviso."""
        title = self.title.casefold()
        if "borrad" in title or "elimin" in title:
            return "eliminar"
        if "editad" in title:
            return "editar"
        if "portería" in title or "porteria" in title:
            return "porteria"
        return "campana"

    @property
    def has_movement_record(self):
        return bool(self.movement_id or self.movement_snapshot)

    @property
    def can_manage_deleted_movement(self):
        return bool(
            self.movement_id
            and self.movement.is_deleted
            and not self.resolution
        )

    @property
    def resolution_label(self):
        if self.resolution:
            return self.get_resolution_display()
        if self.can_manage_deleted_movement:
            return "Pendiente de revisión"
        return ""

    def __str__(self):
        return self.title


class SpreadsheetArchive(models.Model):
    MONTH_CHOICES = MONTHS

    title = models.CharField("título", max_length=160, blank=True)
    original_name = models.CharField("nombre original", max_length=255)
    file = models.FileField("archivo", upload_to=spreadsheet_upload_path)
    extension = models.CharField("extensión", max_length=10)
    file_size = models.PositiveIntegerField("tamaño en bytes", default=0)
    content_fingerprint = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    period_month = models.PositiveSmallIntegerField(
        "mes",
        choices=MONTH_CHOICES,
        null=True,
        blank=True,
    )
    period_year = models.PositiveSmallIntegerField("año", null=True, blank=True)
    notes = models.TextField("notas", blank=True)
    uploaded_at = models.DateTimeField("subido", auto_now_add=True)

    class Meta:
        ordering = ["-period_year", "-period_month", "-uploaded_at"]
        verbose_name = "archivo Excel"
        verbose_name_plural = "archivos Excel"

    @property
    def display_title(self):
        return self.title or self.original_name

    @property
    def period_label(self):
        if self.period_month and self.period_year:
            month = dict(self.MONTH_CHOICES).get(self.period_month)
            return f"{month} {self.period_year}"
        if self.period_year:
            return str(self.period_year)
        return "Sin período"

    @property
    def size_label(self):
        if self.file_size >= 1024 * 1024:
            return f"{self.file_size / (1024 * 1024):.1f} MB"
        if self.file_size >= 1024:
            return f"{self.file_size / 1024:.1f} KB"
        return f"{self.file_size} B"

    @property
    def download_name(self):
        title = (self.display_title or Path(self.original_name).stem).strip()
        if not title.lower().endswith(self.extension.lower()):
            title = f"{title}{self.extension}"
        return get_valid_filename(title)

    def __str__(self):
        return self.display_title


class OperationReceipt(models.Model):
    id = models.UUIDField(primary_key=True, editable=False)
    user = models.ForeignKey(AppUser, on_delete=models.CASCADE)
    fingerprint = models.CharField(max_length=64)
    status = models.PositiveSmallIntegerField()
    location = models.TextField(blank=True)
    uploaded_bytes = models.PositiveBigIntegerField(default=0)
    response_body = models.TextField(blank=True)
    response_type = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class OfflineSubmission(models.Model):
    """Salida o entrada enviada desde Portería con un código único del dispositivo.

    El código evita duplicados cuando un envío se reintenta, y los envíos con
    problema quedan guardados con sus datos para que nadie pierda lo cargado.
    """

    KIND_DEPARTURE = "departure"
    KIND_ENTRY = "entry"
    KIND_CHOICES = [(KIND_DEPARTURE, "Salida"), (KIND_ENTRY, "Entrada")]
    STATUS_OK = "ok"
    STATUS_ERROR = "error"
    STATUS_DISCARDED = "discarded"
    STATUS_CHOICES = [(STATUS_OK, "Registrado"), (STATUS_ERROR, "Con problema"), (STATUS_DISCARDED, "Descartado")]

    client_id = models.UUIDField("código del dispositivo", unique=True)
    kind = models.CharField("tipo", max_length=12, choices=KIND_CHOICES)
    status = models.CharField("estado", max_length=10, choices=STATUS_CHOICES)
    movement = models.ForeignKey(
        Movement,
        verbose_name="movimiento",
        related_name="offline_submissions",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    was_offline = models.BooleanField("cargado sin conexión", default=False)
    occurred_at = models.DateTimeField("hora del registro", null=True, blank=True)
    device = models.CharField("equipo", max_length=120, blank=True)
    user_name = models.CharField("usuario", max_length=80, blank=True)
    payload = models.JSONField("datos enviados", default=dict, blank=True)
    errors = models.JSONField("problemas", default=list, blank=True)
    created_at = models.DateTimeField("recibido", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        verbose_name = "envío de Portería"
        verbose_name_plural = "envíos de Portería"
        indexes = [models.Index(fields=["status", "-created_at"], name="flota_offline_status_idx")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.client_id} ({self.get_status_display()})"


class PushDevice(models.Model):
    """Teléfono o navegador que recibe notificaciones de la app."""

    KIND_ADMIN = "admin"
    KIND_MOVEMENTS = "movimientos"
    KIND_OVERDUE = "afuera"
    KIND_PUNCHES = "fichadas"
    KIND_FICHADOR = "fichador"
    KIND_CHOICES = [
        (KIND_ADMIN, "Avisos de administración"),
        (KIND_MOVEMENTS, "Cada salida y entrada"),
        (KIND_OVERDUE, "Vehículo afuera demasiado tiempo"),
        (KIND_PUNCHES, "Fichadas en tiempo real"),
        (KIND_FICHADOR, "Problemas del fichador"),
    ]
    OVERDUE_CHOICES = [(2, "2 horas"), (4, "4 horas"), (6, "6 horas"), (8, "8 horas"), (12, "12 horas")]

    user = models.ForeignKey(AppUser, verbose_name="usuario", related_name="push_devices", on_delete=models.CASCADE)
    endpoint = models.URLField("dirección de envío", max_length=700, unique=True)
    p256dh = models.CharField(max_length=140)
    auth = models.CharField(max_length=60)
    label = models.CharField("equipo", max_length=120, blank=True)
    kinds = models.JSONField("avisos", default=list, blank=True)
    overdue_hours = models.PositiveSmallIntegerField("aviso de vehículo afuera", default=8, choices=OVERDUE_CHOICES)
    # Avisos ya enviados a este equipo (viajes avisados, resumen del día).
    state = models.JSONField(default=dict, blank=True)
    failures = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    last_sent_at = models.DateTimeField("último aviso", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "equipo con notificaciones"
        verbose_name_plural = "equipos con notificaciones"

    def __str__(self):
        return f"{self.user} · {self.label or 'equipo'}"
