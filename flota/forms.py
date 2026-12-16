from datetime import timedelta
from pathlib import Path
import json
import re
import unicodedata

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from .models import (
    AccessEntry,
    AppUser,
    AttendanceImport,
    ConcreteDelivery,
    FrequentDriver,
    Movement,
    MovementRemittance,
    StaffGroup,
    StaffMember,
    SpreadsheetArchive,
    Vehicle,
    VehicleAlias,
    WorkSite,
    Supplier,
    SupplierDelivery,
    toll_worksite_for,
)
from .services.upload_safety import validate_upload
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password

# Contraseñas de arranque históricas, públicas en el repositorio.
KNOWN_INITIAL_PASSWORDS = {'1573'}


def check_new_password(password):
    if password in KNOWN_INITIAL_PASSWORDS:
        raise ValidationError("Esa es la contraseña inicial pública. Elegí otra.")
    validate_password(password)
from .services.suggestions import ranked_suggestions


MILEAGE_WARNING_DELTA = 2000
LONG_TEXT_MAX_LENGTH = 255
MAX_LENGTH_MESSAGE = "Máximo %(limit_value)d caracteres: escribiste %(show_value)d. Acortá el texto para guardar."
MISSING_DRIVER_MESSAGE = "Elegí un chofer habitual o escribí otro chofer."
ALLOWED_SPREADSHEET_EXTENSIONS = {".xlsx", ".xls", ".csv", ".tsv"}
ALLOWED_ATTENDANCE_EXTENSIONS = {".dat", ".txt", ".csv"}


def is_legacy_weekend_guard_group_name(value):
    """Reconoce el antiguo grupo 24 hs, reemplazado por la asignación secundaria."""
    normalized = "".join(str(value or "").lower().split())
    return normalized in {"24h", "24hs"}


class PasswordChangeForm(forms.Form):
    current_password = forms.CharField(
        label="Contraseña actual",
        widget=forms.PasswordInput(attrs={"autofocus": True, "autocomplete": "current-password"}),
    )
    new_password = forms.CharField(
        label="Nueva contraseña",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    confirm_password = forms.CharField(
        label="Confirmar nueva contraseña",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, app_user, *args, **kwargs):
        self.app_user = app_user
        super().__init__(*args, **kwargs)

    def clean_current_password(self):
        password = self.cleaned_data["current_password"]
        if not self.app_user.check_password(password):
            raise ValidationError("La contraseña no es correcta.")
        return password

    def clean_new_password(self):
        password = self.cleaned_data["new_password"]
        check_new_password(password)
        if self.app_user.password_hash and check_password(password, self.app_user.password_hash):
            raise ValidationError("La nueva contraseña tiene que ser distinta de la actual.")
        return password

    def clean(self):
        cleaned = super().clean()
        new_password = cleaned.get("new_password")
        confirm_password = cleaned.get("confirm_password")
        if new_password and confirm_password and new_password != confirm_password:
            self.add_error("confirm_password", "Las contraseñas no coinciden.")
        return cleaned

    def save(self):
        self.app_user.set_password(self.cleaned_data["new_password"])
        self.app_user.save(update_fields=["password_hash"])
        return self.app_user


class PhotoSizeMixin:
    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and getattr(photo, "size", 0) > 4 * 1024 * 1024:
            raise ValidationError("La foto no puede superar 4 MB.")
        if photo and not getattr(photo, "_committed", False):
            header = photo.read(12)
            photo.seek(0)
            if not (header.startswith(b'\xff\xd8\xff') or
                    header.startswith(b'\x89PNG\r\n\x1a\n') or
                    (header[:4] == b'RIFF' and header[8:12] == b'WEBP')):
                raise ValidationError("Formato de imagen inválido. Usá JPEG, PNG o WEBP.")
        return photo


class UserPhotoForm(PhotoSizeMixin, forms.ModelForm):
    class Meta:
        model = AppUser
        fields = ["photo"]
        labels = {
            "photo": "Foto",
        }
        widgets = {
            "photo": forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        }


class UserPermissionsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .permissions import CHOICES
        self.fields['custom_permissions'] = forms.BooleanField(
            label='Elegir permisos individuales', required=False,
            help_text='Desactivado: conserva los permisos del rol. Activado: solo permite las acciones marcadas.',
            initial=self.instance.permissions is not None,
        )
        self.fields['permission_selection'] = forms.MultipleChoiceField(
            label='Permisos por acción', choices=CHOICES, required=False,
            widget=forms.CheckboxSelectMultiple, initial=self.instance.permissions or [],
        )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('custom_permissions'):
            selected = cleaned.get('permission_selection', [])
            current = getattr(self, 'current_user', None)
            if current and current.pk == self.instance.pk and 'users.manage' not in selected:
                self.add_error('permission_selection', 'No podés quitarte el permiso para administrar usuarios.')
        return cleaned

    def save(self, commit=True):
        self.instance.permissions = (
            self.cleaned_data.get('permission_selection', [])
            if self.cleaned_data.get('custom_permissions') else None
        )
        return super().save(commit=commit)


class AppUserBaseForm(PhotoSizeMixin, UserPermissionsMixin, forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        # Misma política en escritorio y web (AUTH_PASSWORD_VALIDATORS).
        field = 'new_password' if 'new_password' in self.fields else 'password'
        if cleaned.get(field):
            try:
                check_new_password(cleaned[field])
            except ValidationError as error:
                self.add_error(field, error)
        self.check_delegated_limits(cleaned)
        return cleaned

    def check_delegated_limits(self, cleaned):
        """Quien administra usuarios sin ser administrador sólo delega lo que ya tiene."""
        current = getattr(self, 'current_user', None)
        if not current or current.can_manage_all:
            return
        if self.instance.pk and self.instance.pk != current.pk and (
                self.instance.can_manage_all or self.instance.is_owner):
            raise ValidationError("Sólo un administrador puede editar a otro administrador.")
        if cleaned.get('role') == AppUser.ROLE_ADMIN:
            self.add_error('role', "Sólo un administrador puede otorgar el rol de administrador.")
        if not cleaned.get('custom_permissions'):
            self.add_error('custom_permissions', "Elegí permisos individuales: no podés asignar los permisos del rol.")
            return
        extra = set(cleaned.get('permission_selection', [])) - set(current.permissions or [])
        if extra:
            self.add_error('permission_selection', "No podés otorgar permisos que no tenés.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if getattr(settings, 'CLOUD_MODE', False) and self.instance.is_owner:
            for key, value in {'name': self.instance.name, 'role': 'admin', 'active': True,
                               'requires_password': True, 'custom_permissions': False}.items():
                if key in self.fields:
                    self.fields[key].disabled = True
                    self.initial[key] = value

    class Meta:
        model = AppUser
        fields = ["name", "role", "requires_password", "photo", "active"]
        labels = {
            "name": "Nombre",
            "role": "Permisos",
            "requires_password": "Pedir contraseña al ingresar",
            "photo": "Foto",
            "active": "Activo",
        }
        widgets = {
            "name": forms.TextInput(attrs={"autofocus": True}),
            "photo": forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        }


class AppUserCreateForm(AppUserBaseForm):
    def __init__(self, *args, current_user=None, **kwargs):
        self.current_user = current_user
        super().__init__(*args, **kwargs)

    password = forms.CharField(
        label="Contraseña",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    confirm_password = forms.CharField(
        label="Confirmar contraseña",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean(self):
        cleaned = super().clean()
        requires_password = cleaned.get("requires_password")
        password = cleaned.get("password")
        confirm_password = cleaned.get("confirm_password")
        if requires_password and not password:
            self.add_error("password", "Cargá una contraseña o desactivá el requisito de clave.")
        if password and password != confirm_password:
            self.add_error("confirm_password", "Las contraseñas no coinciden.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.requires_password = self.cleaned_data.get("requires_password", True)
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        else:
            user.password_hash = ""
        if commit:
            user.save()
            self.save_m2m()
        return user


class AppUserEditForm(AppUserBaseForm):
    new_password = forms.CharField(
        label="Nueva contraseña",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    confirm_password = forms.CharField(
        label="Confirmar nueva contraseña",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, current_user, *args, **kwargs):
        self.current_user = current_user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        requires_password = cleaned.get("requires_password")
        new_password = cleaned.get("new_password")
        confirm_password = cleaned.get("confirm_password")
        if new_password and new_password != confirm_password:
            self.add_error("confirm_password", "Las contraseñas no coinciden.")
        if requires_password and not (self.instance.password_hash or new_password):
            self.add_error("new_password", "Cargá una contraseña para poder pedir clave al ingresar.")
        if self.instance.pk == self.current_user.pk:
            if cleaned.get("role") != AppUser.ROLE_ADMIN and not (
                cleaned.get('custom_permissions') and 'users.manage' in cleaned.get('permission_selection', [])
            ):
                self.add_error("role", "No podés quitarte tus propios permisos de administrador.")
            if cleaned.get("active") is False:
                self.add_error("active", "No podés inactivar tu propio usuario.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("new_password"):
            user.set_password(self.cleaned_data["new_password"])
        if commit:
            user.save()
            self.save_m2m()
        return user


class StaffMemberForm(forms.ModelForm):
    class Meta:
        model = StaffMember
        fields = ["dni", "document_number", "full_name", "group", "work_schedule", "weekend_guard", "active", "notes"]
        labels = {
            "dni": "ID fichador",
            "document_number": "DNI real",
            "full_name": "Nombre y apellido",
            "weekend_guard": "Guardia 24 hs (solo sábados y domingos)",
            "active": "Activo",
            "notes": "Observación",
        }
        help_texts = {
            "dni": "Es el número que viene en el fichero. Puede ser 2, 15, 44169958, etc.",
            "document_number": "Opcional. Usalo si el ID del fichador no coincide con el DNI real.",
            "weekend_guard": "Asignación secundaria: conserva su grupo principal y su jornada normal durante la semana.",
        }
        widgets = {
            "dni": forms.TextInput(attrs={"autofocus": True, "inputmode": "numeric"}),
            "document_number": forms.TextInput(attrs={"inputmode": "numeric"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Mantiene compatibles las altas antiguas y los accesos directos desde
        # "Poner nombre": si no llega la jornada, se usa mañana por defecto.
        self.fields["work_schedule"].required = False
        self.fields["group"].empty_label = "Sin grupo"
        if not self.instance.pk and self.initial.get("dni"):
            # Viene de «Poner nombre»: el ID ya está cargado, falta el nombre.
            self.fields["dni"].widget.attrs.pop("autofocus", None)
            self.fields["full_name"].widget.attrs["autofocus"] = True
        group_queryset = self.fields["group"].queryset
        legacy_group_ids = [
            group.pk
            for group in group_queryset.only("pk", "name")
            if is_legacy_weekend_guard_group_name(group.name)
        ]
        self.fields["group"].queryset = group_queryset.exclude(pk__in=legacy_group_ids)

    def clean_dni(self):
        dni = "".join(char for char in self.cleaned_data["dni"] if char.isdigit())
        if not dni:
            raise ValidationError("Ingresá el ID que usa el fichador.")
        return dni

    def clean_document_number(self):
        return "".join(char for char in self.cleaned_data.get("document_number", "") if char.isdigit())

    def clean_work_schedule(self):
        return self.cleaned_data.get("work_schedule") or StaffMember.SCHEDULE_MORNING


class StaffGroupForm(forms.ModelForm):
    class Meta:
        model = StaffGroup
        fields = ["name", "active", "notes"]
        labels = {
            "name": "Nombre del grupo",
            "active": "Activo",
            "notes": "Observación",
        }
        widgets = {
            "name": forms.TextInput(attrs={"autofocus": True}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if is_legacy_weekend_guard_group_name(name):
            raise ValidationError(
                "Guardia 24 hs se asigna como opción secundaria desde la ficha de cada persona."
            )
        return name


class StaffListUploadForm(forms.Form):
    file = forms.FileField(
        label="Lista de personal",
        help_text="Acepta CSV, TXT o DAT con ID fichador, nombre y DNI real opcional en cada línea.",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,.txt,.dat"}),
    )

    def clean_file(self):
        uploaded_file = self.cleaned_data["file"]
        validate_upload(uploaded_file)
        extension = Path(uploaded_file.name).suffix.lower()
        if extension not in ALLOWED_ATTENDANCE_EXTENSIONS:
            raise ValidationError("Subí un archivo .csv, .txt o .dat.")
        if uploaded_file.size == 0:
            raise ValidationError("El archivo está vacío.")
        return uploaded_file


class AttendanceDatUploadForm(forms.Form):
    file = forms.FileField(
        label="Archivo DAT",
        help_text="Acepta .DAT, .TXT o .CSV del fichero.",
        widget=forms.ClearableFileInput(attrs={"accept": ".dat,.txt,.csv"}),
    )
    fallback_date = forms.DateField(
        label="Fecha si el archivo no la trae",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Opcional. Solo se usa en las líneas que traen la hora sin la fecha.",
    )
    notes = forms.CharField(
        label="Notas",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Opcional. Se ve en el detalle de la carga.",
    )

    def clean_file(self):
        uploaded_file = self.cleaned_data["file"]
        validate_upload(uploaded_file)
        extension = Path(uploaded_file.name).suffix.lower()
        if extension not in ALLOWED_ATTENDANCE_EXTENSIONS:
            raise ValidationError("Subí un archivo .dat, .txt o .csv.")
        if uploaded_file.size == 0:
            raise ValidationError("El archivo está vacío.")
        return uploaded_file


class AttendanceImportForm(forms.ModelForm):
    class Meta:
        model = AttendanceImport
        fields = ["original_name", "fallback_date", "notes"]
        labels = {
            "original_name": "Nombre de la carga",
            "fallback_date": "Fecha usada si faltaba en el archivo",
            "notes": "Notas",
        }
        help_texts = {
            "original_name": "Es el nombre con el que se ve en Cargas.",
            "fallback_date": "Queda como referencia: cambiarla no vuelve a procesar las fichadas ya importadas.",
        }
        widgets = {
            "original_name": forms.TextInput(attrs={"autofocus": True}),
            "fallback_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }


def chip_values(raw):
    """JSON en formularios nuevos; líneas en registros históricos y clientes sin JS."""
    if isinstance(raw, list):
        values = raw
    elif str(raw or "").lstrip().startswith("["):
        try:
            values = json.loads(raw)
        except (ValueError, TypeError):
            raise forms.ValidationError("La lista no es válida.")
    else:
        values = str(raw or "").splitlines()
    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
        raise forms.ValidationError("La lista debe contener solamente textos.")
    return values


class ChipField(forms.CharField):
    def __init__(self, *args, remits=False, **kwargs):
        self.remits = remits
        self.legacy_values = []
        self.item_limit = kwargs.pop("max_length", 160)
        kwargs["widget"] = forms.Textarea(attrs={"rows": 2, "data-chips": "remits" if remits else "names"})
        super().__init__(*args, max_length=10000, **kwargs)

    def to_python(self, value):
        values = chip_values(value)
        result = []
        for raw in values:
            if not raw.strip():
                continue
            if self.remits:
                # Se permite conservar literalmente un remito histórico irregular.
                if raw not in self.legacy_values and (any(c.isspace() for c in raw) or "," in raw or len(raw) > 80):
                    raise forms.ValidationError("Cada remito debe tener hasta 80 caracteres, sin espacios ni comas.")
                item = raw if raw in self.legacy_values else raw.upper()
            else:
                item = raw.strip()
                if "\n" in item or "\r" in item:
                    raise forms.ValidationError("Cada burbuja debe contener una sola persona o destino.")
                if len(item) > self.item_limit:
                    raise forms.ValidationError(f"Cada persona o destino admite hasta {self.item_limit} caracteres.")
            if item not in result:
                result.append(item)
        if self.remits and len(result) > 10 and result != self.legacy_values:
            raise forms.ValidationError("Se permiten como máximo 10 remitos por salida.")
        return json.dumps(result, ensure_ascii=False) if self.remits else "\n".join(result)


class MovementChipsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "remittances" in self.fields and getattr(self, "movement", None):
            self.fields["remittances"].legacy_values = list(self.movement.remittances.values_list("number", flat=True))


def parse_remittances(raw_value):
    return list(dict.fromkeys(item for item in chip_values(raw_value) if item))


def remittances_to_text(movement):
    return json.dumps([remittance.number for remittance in movement.remittances.all()], ensure_ascii=False)


def sync_remittances(movement, raw_value):
    numbers = parse_remittances(raw_value or "")
    movement.remittances.all().delete()
    MovementRemittance.objects.bulk_create(
        [MovementRemittance(movement=movement, number=number) for number in numbers]
    )
    # Un prefetch previo quedaría desactualizado después de reemplazar los remitos.
    getattr(movement, "_prefetched_objects_cache", {}).pop("remittances", None)


INTERNAL_MATCH_MIN_LENGTH = 3
EXTERNAL_CONFIRM_LABEL = "Es un vehículo externo igual"


def match_words(value):
    """Palabras en minúsculas y sin tildes: «Camión AA-033-OY» -> ["camion", "aa", "033", "oy"]."""
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", text)


def simple_match_text(value):
    return "".join(match_words(value))


def contains_whole_words(words, candidate):
    """El candidato aparece formado por palabras completas y seguidas, nunca dentro de otra palabra."""
    for start in range(len(words)):
        joined = ""
        for word in words[start:]:
            joined += word
            if joined == candidate:
                return True
            if not candidate.startswith(joined):
                break
    return False


def find_internal_vehicle_match(value):
    """Devuelve (vehículo propio, texto que coincidió) o None si el texto es externo.

    Coincide el texto completo igual a un nombre, patente o alias, o una patente o
    identificador con dígitos como palabras completas dentro de un texto más largo.
    Los nombres y alias sin dígitos («Ranger», «CARGO») no cuentan dentro de una
    descripción: un vehículo externo puede ser del mismo modelo que uno propio.
    """
    words = match_words(value)
    normalized = "".join(words)
    if not normalized:
        return None
    candidates = []
    for vehicle in Vehicle.objects.all():
        candidates += [(vehicle, vehicle.identifier), (vehicle, vehicle.name)]
    for alias in VehicleAlias.objects.filter(active=True).select_related("vehicle"):
        candidates.append((alias.vehicle, alias.alias))
    candidates = [(vehicle, text, simple_match_text(text)) for vehicle, text in candidates]
    candidates = [candidate for candidate in candidates if candidate[2]]

    for vehicle, text, key in candidates:
        if key == normalized:
            return vehicle, text
    searchable = [
        candidate for candidate in candidates
        if len(candidate[2]) >= INTERNAL_MATCH_MIN_LENGTH and any(char.isdigit() for char in candidate[2])
    ]
    for vehicle, text, key in searchable:
        if contains_whole_words(words, key):
            return vehicle, text
    return None


class InternalVehicleCheckMixin:
    """Avisa si el vehículo externo parece de la flota propia y deja confirmarlo."""

    internal_vehicle_match = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["external_confirmed"] = forms.BooleanField(label=EXTERNAL_CONFIRM_LABEL, required=False)

    def vehicle_text_needs_check(self, vehicle_text):
        return True

    def check_internal_vehicle(self, cleaned):
        vehicle_text = cleaned.get("vehicle_text")
        if not vehicle_text or not self.vehicle_text_needs_check(vehicle_text):
            return
        self.internal_vehicle_match = find_internal_vehicle_match(vehicle_text)
        if self.internal_vehicle_match and not cleaned.get("external_confirmed"):
            vehicle, matched_text = self.internal_vehicle_match
            own_texts = {simple_match_text(vehicle.name), simple_match_text(vehicle.identifier)}
            reason = "" if simple_match_text(matched_text) in own_texts else f" (por «{matched_text}»)"
            self.add_error(
                "vehicle_text",
                f"Coincide con {vehicle.display_name}, de la flota propia{reason}. "
                f"Si es externo, marcá «{EXTERNAL_CONFIRM_LABEL}» y guardá de nuevo.",
            )


def allow_long_text(field):
    """El servidor informa el límite; el navegador no recorta el texto en silencio."""
    field.error_messages["max_length"] = MAX_LENGTH_MESSAGE
    field.widget.attrs.pop("maxlength", None)


def local_datetime_value(value):
    if not value:
        return ""
    return timezone.localtime(value).strftime("%Y-%m-%dT%H:%M")


def recalculate_vehicle_current_km(vehicle):
    if not vehicle.tracks_mileage or vehicle.uses_estimated_distance:
        vehicle.current_km = None
        vehicle.save(update_fields=["current_km", "updated_at"])
        return

    movements = Movement.objects.filter(vehicle=vehicle, distance_is_estimated=False).filter(
        Q(departure_km__isnull=False) | Q(return_km__isnull=False)
    ).only("departure_at", "departure_km", "return_at", "return_km")
    latest_at = None
    latest_km = None
    # Las correcciones sin movimiento son lecturas del odómetro con su fecha.
    adjustment = vehicle.km_adjustments.order_by("-adjusted_at", "-pk").first()
    if adjustment:
        latest_at, latest_km = adjustment.adjusted_at, adjustment.km
    for movement in movements:
        if movement.departure_km is not None and (latest_at is None or movement.departure_at >= latest_at):
            latest_at = movement.departure_at
            latest_km = movement.departure_km
        if movement.return_at and movement.return_km is not None and (latest_at is None or movement.return_at >= latest_at):
            latest_at = movement.return_at
            latest_km = movement.return_km

    vehicle.current_km = latest_km
    vehicle.save(update_fields=["current_km", "updated_at"])


class VehicleKmAdjustmentForm(forms.Form):
    km = forms.IntegerField(
        label="KM u horas actuales", min_value=0, max_value=9_999_999,
        widget=forms.NumberInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
        help_text="El número que marca hoy el tablero. No registra una salida ni una entrada.",
    )
    note = forms.CharField(
        label="Motivo", max_length=120, required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ej.: uso interno en el predio"}),
    )

    def __init__(self, *args, vehicle=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.vehicle = vehicle

    def clean(self):
        cleaned = super().clean()
        if self.vehicle is not None and Movement.objects.open().filter(vehicle=self.vehicle).exists():
            raise ValidationError("El vehículo está afuera: el KM se actualiza al registrar su entrada.")
        if self.vehicle is not None and not self.vehicle.uses_odometer:
            raise ValidationError("Este vehículo no controla el KM del tablero.")
        return cleaned


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ["name", "identifier", "kind", "tracks_mileage", "uses_estimated_distance", "active"]
        widgets = {
            "name": forms.TextInput(attrs={"autofocus": True}),
            "identifier": forms.TextInput(attrs={"placeholder": "Opcional"}),
            "kind": forms.RadioSelect,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        kind = self.fields["kind"]
        kind.required = True
        kind.choices = Vehicle.KIND_CHOICES
        kind.error_messages["required"] = "Elegí el tipo de vehículo."


class FrequentDriverForm(forms.ModelForm):
    class Meta:
        model = FrequentDriver
        fields = ["name", "active"]
        labels = {
            "name": "Nombre",
            "active": "Activo",
        }
        widgets = {
            "name": forms.TextInput(attrs={"autofocus": True}),
        }


class TollVehicleChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return obj.display_name if obj.active else f"{obj.display_name} (inactivo)"


class WorkSiteForm(forms.ModelForm):
    toll_vehicles = TollVehicleChoiceField(
        label="Patentes que pagan peaje en esta obra",
        queryset=Vehicle.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Las salidas hacia esta obra con estas patentes se marcan como peaje automáticamente.",
    )

    class Meta:
        model = WorkSite
        fields = ["name", "active", "toll_vehicles"]
        labels = {
            "name": "Obra / destino",
            "active": "Activo",
        }
        widgets = {
            "name": forms.TextInput(attrs={"autofocus": True}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Un vehículo inactivo ya marcado se sigue mostrando para no perderlo al guardar.
        available = Q(active=True)
        if self.instance.pk:
            available |= Q(toll_worksites=self.instance)
        self.fields["toll_vehicles"].queryset = (
            Vehicle.objects.filter(available).distinct().order_by("name", "identifier")
        )


class MovementSuggestionsMixin:
    """Un campo editable con sugerencias, compartido por altas y ediciones."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sources = {
            "driver_custom": ("driver", "Chofer"),
            "driver_name": ("driver", "Chofer"),
            "destination_custom": ("destination", "Obra / destino"),
            "destination": ("destination", "Obra / destino"),
        }
        for name, (source, label) in sources.items():
            if name in self.fields:
                field = self.fields[name]
                field.label = label
                field.widget.attrs.update({
                    "data-suggestions": json.dumps(ranked_suggestions(source)),
                    "placeholder": "Escribir o seleccionar…", "autocomplete": "off",
                })
        for name in ("driver_choice", "worksite_choice"):
            if name in self.fields:
                self.fields[name].widget = forms.HiddenInput()
        if "vehicle_text" in self.fields:
            user = getattr(self, 'app_user', None)
            if user is None or user.permissions is None or 'accesses.view' in user.permissions:
                self.fields["vehicle_text"].widget.attrs["data-suggestions"] = json.dumps(ranked_suggestions("vehicle"))
        if "vehicle" in self.fields:
            self.fields["vehicle"].widget.attrs["data-search-select"] = "true"


class AccessEntryForm(InternalVehicleCheckMixin, MovementSuggestionsMixin, forms.ModelForm):
    driver_choice = forms.ModelChoiceField(
        label="Chofer habitual",
        queryset=FrequentDriver.objects.none(),
        required=False,
        empty_label="Elegir chofer habitual",
    )
    driver_custom = forms.CharField(
        label="Otro chofer",
        max_length=LONG_TEXT_MAX_LENGTH,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Escribir si no está en la lista"}),
    )

    class Meta:
        model = AccessEntry
        fields = ["vehicle_text", "notes"]
        labels = {
            "vehicle_text": "Vehículo externo",
            "notes": "Observación",
        }
        widgets = {
            "vehicle_text": forms.TextInput(attrs={"placeholder": "Patente, modelo o identificación"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        self.app_user = kwargs.pop("app_user", None)
        super().__init__(*args, **kwargs)
        self.fields["driver_choice"].queryset = FrequentDriver.objects.filter(active=True).order_by("name")
        self.fields["notes"].required = False
        allow_long_text(self.fields["driver_custom"])
        allow_long_text(self.fields["vehicle_text"])

    def clean(self):
        cleaned = super().clean()
        self.check_internal_vehicle(cleaned)
        driver_choice = cleaned.get("driver_choice")
        driver_custom = (cleaned.get("driver_custom") or "").strip()
        if driver_custom:
            cleaned["driver_name"] = driver_custom
        elif driver_choice:
            cleaned["driver_name"] = driver_choice.name
        elif not self.has_error("driver_custom"):
            self.add_error("driver_choice", MISSING_DRIVER_MESSAGE)
        return cleaned

    def save(self, commit=True):
        entry = super().save(commit=False)
        entry.driver_name = self.cleaned_data["driver_name"]
        if self.app_user:
            entry.created_by_name = self.app_user.display_name
        if commit:
            entry.save()
        return entry


class AccessEntryEditForm(InternalVehicleCheckMixin, MovementSuggestionsMixin, forms.ModelForm):
    class Meta:
        model = AccessEntry
        fields = ["entered_at", "exited_at", "driver_name", "vehicle_text", "notes"]
        labels = {
            "entered_at": "Hora de entrada",
            "exited_at": "Hora de salida",
            "driver_name": "Chofer",
            "vehicle_text": "Vehículo externo",
            "notes": "Observación",
        }
        widgets = {
            "entered_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "exited_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        allow_long_text(self.fields["driver_name"])
        allow_long_text(self.fields["vehicle_text"])

    def vehicle_text_needs_check(self, vehicle_text):
        # Un acceso ya guardado se corrige sin volver a confirmar el mismo vehículo.
        return simple_match_text(vehicle_text) != simple_match_text(self.instance.vehicle_text)

    def clean(self):
        cleaned = super().clean()
        self.check_internal_vehicle(cleaned)
        return cleaned


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def clean(self, data, initial=None):
        single_file_clean = super().clean
        files = list(data) if isinstance(data, (list, tuple)) else [data] if data else []
        if not files:
            if self.required:
                raise ValidationError(self.error_messages["required"], code="required")
            return []
        return [single_file_clean(item, initial) for item in files]


def infer_period_from_filename(filename):
    lower_name = Path(filename).stem.lower()
    month_map = {
        "enero": 1,
        "febrero": 2,
        "marzo": 3,
        "abril": 4,
        "mayo": 5,
        "junio": 6,
        "julio": 7,
        "agosto": 8,
        "septiembre": 9,
        "setiembre": 9,
        "octubre": 10,
        "noviembre": 11,
        "diciembre": 12,
    }
    month = next((value for label, value in month_map.items() if label in lower_name), None)
    year = None
    for token in lower_name.replace("-", " ").replace("_", " ").split():
        if token.isdigit() and len(token) == 4:
            year = int(token)
            break
    return month, year


class SpreadsheetUploadForm(forms.Form):
    files = MultipleFileField(
        label="Archivos Excel",
        widget=MultipleFileInput(
            attrs={
                "multiple": True,
                "accept": ".xlsx,.xls,.csv,.tsv",
            }
        ),
        help_text="Podés seleccionar varios archivos juntos.",
    )
    period_month = forms.ChoiceField(
        label="Mes",
        required=False,
        choices=[("", "Detectar por nombre o dejar vacío")] + SpreadsheetArchive.MONTH_CHOICES,
    )
    period_year = forms.IntegerField(
        label="Año",
        required=False,
        min_value=2000,
        max_value=2100,
        help_text="Opcional. Usalo si todos los archivos cargados son del mismo año.",
    )
    notes = forms.CharField(
        label="Notas",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def clean_files(self):
        files = self.cleaned_data["files"]
        if len(files) > settings.MAX_UPLOAD_FILES or sum(file.size for file in files) > 20 * 1024 * 1024:
            raise ValidationError('Subí como máximo 5 archivos y 20 MB por carga.')
        for uploaded_file in files:
            validate_upload(uploaded_file)
            extension = Path(uploaded_file.name).suffix.lower()
            if extension not in ALLOWED_SPREADSHEET_EXTENSIONS:
                raise ValidationError("Solo se permiten archivos .xlsx, .xls, .csv o .tsv.")
            if uploaded_file.size == 0:
                raise ValidationError("No se pueden subir archivos vacíos.")
        return files

    def clean(self):
        cleaned = super().clean()
        from .services.import_identity import archive_identity, archive_already_exists
        seen = set()
        for upload in cleaned.get('files', []):
            month, year = infer_period_from_filename(upload.name)
            month = int(cleaned['period_month']) if cleaned.get('period_month') else month
            year = cleaned.get('period_year') or year
            identity = archive_identity(upload, month, year)
            if identity in seen or archive_already_exists(identity, upload.size, month, year):
                self.add_error('files', 'Ya existe un archivo con el mismo contenido y período. No se subió ningún archivo.')
                break
            seen.add(identity)
        return cleaned

    def save(self):
        created = []
        form_month = self.cleaned_data.get("period_month")
        form_year = self.cleaned_data.get("period_year")
        notes = self.cleaned_data.get("notes", "")

        for uploaded_file in self.cleaned_data["files"]:
            inferred_month, inferred_year = infer_period_from_filename(uploaded_file.name)
            period_month = int(form_month) if form_month else inferred_month
            period_year = form_year or inferred_year
            extension = Path(uploaded_file.name).suffix.lower()
            from .services.import_identity import archive_identity
            identity = archive_identity(uploaded_file, period_month, period_year)
            created.append(
                SpreadsheetArchive.objects.create(
                    content_fingerprint=identity,
                    title=Path(uploaded_file.name).stem,
                    original_name=uploaded_file.name,
                    file=uploaded_file,
                    extension=extension,
                    file_size=uploaded_file.size,
                    period_month=period_month,
                    period_year=period_year,
                    notes=notes,
                )
            )
        return created


class SpreadsheetArchiveForm(forms.ModelForm):
    class Meta:
        model = SpreadsheetArchive
        fields = ["title", "period_month", "period_year", "notes"]
        labels = {
            "title": "Nombre del archivo",
            "period_month": "Mes",
            "period_year": "Año",
            "notes": "Notas",
        }
        widgets = {
            "title": forms.TextInput(attrs={"autofocus": True}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].required = False
        self.fields["title"].help_text = "Cambia el nombre visible y el nombre sugerido al descargar."
        self.fields["period_month"].required = False
        self.fields["period_year"].required = False


QUICK_RETURN_MINUTES = 5


def departure_datetime_for(vehicle, departure_time, exclude=None, now=None):
    """Hora real de salida de hoy para una salida registrada tarde.

    Devuelve un datetime con zona o lanza ValidationError si queda en el futuro o
    antes de la última entrada registrada del mismo vehículo. ``now`` es el
    momento del registro: en los envíos sin conexión, la hora en que se cargó.
    """
    now = timezone.localtime(now) if now else timezone.localtime()
    moment = now.replace(hour=departure_time.hour, minute=departure_time.minute, second=0, microsecond=0)
    if moment > now:
        raise ValidationError("La hora de salida no puede ser posterior a la hora actual.")
    previous = (
        Movement.objects.filter(vehicle=vehicle, is_deleted=False, return_at__isnull=False)
        .exclude(pk=getattr(exclude, "pk", None))
        .order_by("-return_at")
        .first()
    )
    if previous and moment < previous.return_at:
        last = timezone.localtime(previous.return_at).strftime("%H:%M del %d/%m")
        raise ValidationError(f"La hora de salida no puede ser anterior a la última entrada de este vehículo ({last}).")
    return moment


def departure_time_field(label, help_text):
    return forms.TimeField(
        label=label,
        required=False,
        input_formats=["%H:%M"],
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        help_text=help_text,
    )


def trash_field():
    return forms.BooleanField(
        label="Con basura",
        required=False,
        help_text="Marcalo si el vehículo llevó o trajo basura en este viaje.",
    )


class MileageWarningMixin:
    mileage_warning = None

    def mileage_confirmed(self):
        return self.data.get("confirm_mileage") == "1"

    def check_mileage_jump(self, field_name, last_km, new_km):
        if last_km is None or new_km is None:
            return
        if new_km < last_km:
            self.add_error(
                field_name,
                f"El KM nuevo ({new_km}) no puede ser menor al último registrado ({last_km}).",
            )
            return
        if new_km > last_km + MILEAGE_WARNING_DELTA and not self.mileage_confirmed():
            self.mileage_warning = (
                f"El KM ingresado ({new_km}) supera en más de {MILEAGE_WARNING_DELTA} km "
                f"al último registrado ({last_km}). Revisá el dato antes de confirmar."
            )
            self.add_error(field_name, "Confirmá este salto de kilometraje para guardar.")


class DepartureForm(MovementChipsMixin, MileageWarningMixin, MovementSuggestionsMixin, forms.ModelForm):
    toll_worksite = None
    driver_choice = forms.ModelChoiceField(
        label="Chofer habitual",
        queryset=FrequentDriver.objects.none(),
        required=False,
        empty_label="Elegir chofer habitual",
    )
    driver_custom = ChipField(
        label="Otro chofer",
        max_length=120,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Escribir si no está en la lista"}),
    )
    worksite_choice = forms.ModelChoiceField(
        label="Obra",
        queryset=WorkSite.objects.none(),
        required=False,
        empty_label="Elegir obra habitual",
    )
    destination_custom = ChipField(
        label="Otro destino",
        max_length=160,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Escribir si no está en la lista"}),
    )
    remittances = ChipField(remits=True,
        label="Remitos",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Opcional. Agregá hasta 10 remitos, uno por vez, sin espacios ni comas.",
    )
    toll_load = forms.CharField(
        label="Carga de peaje",
        max_length=240,
        required=False,
        widget=forms.HiddenInput(),
    )
    departure_time = departure_time_field(
        "Hora real de salida",
        "Solo si el vehículo salió antes y lo estás registrando ahora. Si lo dejás vacío se usa la hora actual.",
    )
    has_trash = trash_field()

    class Meta:
        model = Movement
        fields = ["vehicle", "departure_km", "remittances", "notes"]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, occurred_at=None, **kwargs):
        # Hora real del registro cuando la salida se cargó sin conexión.
        self.occurred_at = occurred_at
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].label = "Patente / vehículo"
        self.fields["vehicle"].queryset = Vehicle.objects.filter(active=True).order_by("name")
        self.fields["driver_choice"].queryset = FrequentDriver.objects.filter(active=True).order_by("name")
        self.fields["worksite_choice"].queryset = WorkSite.objects.filter(active=True).order_by("name")
        self.fields["departure_km"].required = False
        self.fields["departure_km"].help_text = "Solo se exige si el vehículo controla kilometraje."
        self.fields["departure_km"].widget.attrs.update({"min": "0", "step": "1", "inputmode": "numeric"})
        self.fields["notes"].required = False
        allow_long_text(self.fields["driver_custom"])
        allow_long_text(self.fields["destination_custom"])
        self.order_fields(
            [
                "vehicle",
                "driver_choice",
                "driver_custom",
                "worksite_choice",
                "destination_custom",
                "departure_km",
                "remittances",
                "has_trash",
                "toll_load",
                "departure_time",
                "notes",
            ]
        )

    def clean(self):
        cleaned = super().clean()
        vehicle = cleaned.get("vehicle")
        departure_km = cleaned.get("departure_km")
        driver_choice = cleaned.get("driver_choice")
        driver_custom = (cleaned.get("driver_custom") or "").strip()
        worksite_choice = cleaned.get("worksite_choice")
        destination_custom = (cleaned.get("destination_custom") or "").strip()
        toll_load = (cleaned.get("toll_load") or "").strip()

        if driver_custom:
            cleaned["driver_name"] = driver_custom
        elif driver_choice:
            cleaned["driver_name"] = driver_choice.name
        elif not self.has_error("driver_custom"):
            self.add_error("driver_choice", MISSING_DRIVER_MESSAGE)

        if destination_custom:
            cleaned["destination"] = destination_custom
        elif worksite_choice:
            cleaned["destination"] = worksite_choice.name
        else:
            cleaned["destination"] = ""

        if not vehicle:
            return cleaned

        self.toll_worksite = toll_worksite_for(vehicle, cleaned["destination"])
        if self.toll_worksite and not toll_load:
            self.add_error("toll_load", "Completá la carga del peaje para registrar esta salida.")
        elif not self.toll_worksite:
            cleaned["toll_load"] = ""
        else:
            cleaned["toll_load"] = toll_load

        if Movement.objects.filter(vehicle=vehicle, return_at__isnull=True).exists():
            self.add_error("vehicle", "Este vehículo ya tiene un viaje abierto.")

        cleaned["departure_at"] = None
        if cleaned.get("departure_time"):
            try:
                cleaned["departure_at"] = departure_datetime_for(vehicle, cleaned["departure_time"], now=self.occurred_at)
            except ValidationError as error:
                self.add_error("departure_time", error)
        elif self.occurred_at:
            cleaned["departure_at"] = self.occurred_at

        if vehicle.tracks_mileage and vehicle.uses_estimated_distance:
            cleaned["departure_km"] = None
        elif vehicle.tracks_mileage:
            if departure_km is None:
                self.add_error("departure_km", "Este vehículo controla KM. Registrá el KM de salida.")
            else:
                self.check_mileage_jump("departure_km", vehicle.current_km, departure_km)
        else:
            cleaned["departure_km"] = None

        return cleaned

    def _update_errors(self, errors):
        # El formulario ya valida el KM de salida; Movement.clean() lo repetiría
        # (o pediría el KM aunque esté cargado, si el campo quedó con error).
        if hasattr(errors, "error_dict"):
            for field in [name for name in errors.error_dict if self.has_error(name)]:
                del errors.error_dict[field]
            if not errors.error_dict:
                return
        super()._update_errors(errors)

    def save(self, commit=True):
        movement = super().save(commit=False)
        movement.driver_name = self.cleaned_data["driver_name"]
        movement.destination = self.cleaned_data.get("destination", "")
        movement.is_toll = bool(self.toll_worksite)
        if self.toll_worksite:
            movement.is_toll = True
            movement.toll_load = self.cleaned_data.get("toll_load", "")
        else:
            movement.toll_load = ""
        if not movement.vehicle.tracks_mileage or movement.vehicle.uses_estimated_distance:
            movement.departure_km = None
        if self.cleaned_data.get("departure_at"):
            movement.departure_at = self.cleaned_data["departure_at"]
        if self.occurred_at:
            # Un envío demorado no puede quedar antes de la última entrada del vehículo.
            previous = (
                Movement.objects.filter(vehicle=movement.vehicle, is_deleted=False, return_at__isnull=False)
                .order_by("-return_at").values_list("return_at", flat=True).first()
            )
            if previous and movement.departure_at < previous:
                movement.departure_at = previous
                movement.time_is_uncertain = True
        movement.has_trash = bool(self.cleaned_data.get("has_trash"))
        if commit:
            movement.save()
            sync_remittances(movement, self.cleaned_data.get("remittances", ""))
            if movement.vehicle.uses_odometer and movement.departure_km is not None:
                movement.vehicle.current_km = movement.departure_km
                movement.vehicle.save(update_fields=["current_km", "updated_at"])
            from . import push
            push.movement_departed(movement)
        return movement


class PositiveCubicMetersMixin:
    def clean_cubic_meters(self):
        cubic_meters = self.cleaned_data.get("cubic_meters")
        if cubic_meters is not None and cubic_meters <= 0:
            raise ValidationError("Ingresá una cantidad de hormigón mayor a 0.")
        return cubic_meters


class ConcreteDeliveryForm(PositiveCubicMetersMixin, MovementSuggestionsMixin, forms.ModelForm):
    """La entrada se registra al guardar; la salida se marca desde el historial."""

    class Meta:
        model = ConcreteDelivery
        fields = ["supplier_name", "remittance_number", "cubic_meters", "destination"]
        labels = {"supplier_name": "Hormigonera (opcional)"}
        widgets = {
            "supplier_name": forms.TextInput(attrs={"placeholder": "Nombre de la hormigonera"}),
            "cubic_meters": forms.NumberInput(attrs={"min": "0.01", "step": "0.01", "inputmode": "decimal"}),
            "destination": forms.TextInput(attrs={"placeholder": "Escribir obra o destino"}),
        }


class ConcreteDeliveryEditForm(PositiveCubicMetersMixin, MovementSuggestionsMixin, forms.ModelForm):
    """Permite corregir un ingreso o salida ya registrados."""

    class Meta:
        model = ConcreteDelivery
        fields = ["supplier_name", "remittance_number", "cubic_meters", "destination", "entered_at", "exited_at"]
        labels = {
            "supplier_name": "Hormigonera (opcional)",
            "remittance_number": "Número de remito",
            "cubic_meters": "Cantidad de hormigón (M³)",
            "destination": "Obra o destino",
            "entered_at": "Fecha y hora de entrada",
            "exited_at": "Fecha y hora de salida",
        }
        widgets = {
            "supplier_name": forms.TextInput(attrs={"placeholder": "Nombre de la hormigonera"}),
            "cubic_meters": forms.NumberInput(attrs={"min": "0.01", "step": "0.01", "inputmode": "decimal"}),
            "destination": forms.TextInput(attrs={"placeholder": "Escribir obra o destino"}),
            "entered_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "exited_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "active"]
        labels = {"name": "Nombre", "active": "Activo"}

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if Supplier.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Ese proveedor ya existe.")
        return name


class SupplierDeliveryForm(forms.ModelForm):
    class Meta:
        model = SupplierDelivery
        fields = ["supplier_name", "remittance_number", "merchandise", "exited_at"]
        labels = {"supplier_name": "Proveedor", "remittance_number": "Remito", "merchandise": "Mercadería", "exited_at": "Salida (opcional)"}
        widgets = {
            "merchandise": forms.Textarea(attrs={"rows": 3}),
            "exited_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier_name"].widget.attrs.update({
            "data-suggestions": json.dumps(ranked_suggestions("supplier")),
            "placeholder": "Escribir o seleccionar proveedor…", "autocomplete": "off",
        })


class SupplierDeliveryEditForm(SupplierDeliveryForm):
    class Meta(SupplierDeliveryForm.Meta):
        fields = ["supplier_name", "remittance_number", "merchandise", "entered_at", "exited_at"]
        widgets = dict(SupplierDeliveryForm.Meta.widgets, entered_at=forms.DateTimeInput(
            attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"))


class EntryCloseForm(MovementChipsMixin, MileageWarningMixin, forms.Form):
    return_km = forms.IntegerField(
        label="KM de entrada", min_value=0, required=False,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "pattern": "[0-9]*", "data-km-caret": "end"}),
    )
    remittances = ChipField(remits=True,
        label="Remitos",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Podés agregar o corregir remitos antes de cerrar.",
    )
    notes = forms.CharField(
        label="Observación",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    has_trash = trash_field()
    departure_time = departure_time_field(
        "Hora real de salida",
        "Si el vehículo salió antes, escribí a qué hora salió.",
    )
    quick_return_warning = None

    def __init__(self, movement, *args, occurred_at=None, **kwargs):
        self.movement = movement
        # Hora real de la entrada cuando se cargó sin conexión.
        self.occurred_at = occurred_at
        initial = kwargs.setdefault("initial", {})
        initial.setdefault("remittances", remittances_to_text(movement))
        initial.setdefault("notes", movement.notes)
        initial.setdefault("has_trash", movement.has_trash)
        if movement.vehicle.uses_odometer and movement.departure_km is not None:
            initial.setdefault("return_km", int(str(movement.departure_km)[:3]))
        super().__init__(*args, **kwargs)
        if not movement.vehicle.tracks_mileage:
            self.fields["return_km"].widget = forms.HiddenInput()
        elif movement.vehicle.uses_estimated_distance:
            self.fields["return_km"].label = "KM recorridos estimados"
            self.fields["return_km"].help_text = "Escribí el recorrido estimado del viaje. No se compara contra odómetro."
            self.fields["return_km"].widget.attrs.update({"min": "0", "step": "1", "inputmode": "numeric"})
        else:
            self.fields["return_km"].help_text = "Completá el kilometraje de entrada. El inicio sugerido se puede editar o borrar."
            self.fields["return_km"].widget.attrs.update({"min": "0", "step": "1", "inputmode": "numeric", "autofocus": True})

    def clean(self):
        cleaned = super().clean()
        if not self.movement.is_open:
            raise ValidationError("Este viaje ya fue cerrado.")

        return_km = cleaned.get("return_km")
        vehicle = self.movement.vehicle
        if vehicle.tracks_mileage and vehicle.uses_estimated_distance:
            if return_km is None:
                self.add_error("return_km", "Registrá los KM recorridos estimados.")
        elif vehicle.tracks_mileage:
            if return_km is None:
                self.add_error("return_km", "Este vehículo controla KM. Registrá el KM de entrada.")
            else:
                last_km = vehicle.current_km
                if last_km is None:
                    last_km = self.movement.departure_km
                self.check_mileage_jump("return_km", last_km, return_km)
        else:
            cleaned["return_km"] = None

        cleaned["departure_at"] = None
        departure_time = cleaned.get("departure_time")
        if departure_time:
            try:
                cleaned["departure_at"] = departure_datetime_for(
                    vehicle, departure_time, exclude=self.movement, now=self.occurred_at)
            except ValidationError as error:
                self.add_error("departure_time", error)
        elif not self.occurred_at and self.is_quick_return() and self.data.get("confirm_quick_return") != "1":
            minutes = max(0, int((timezone.now() - self.movement.departure_at).total_seconds() // 60))
            elapsed = "menos de un minuto" if minutes < 1 else f"{minutes} minuto{'s' if minutes != 1 else ''}"
            self.quick_return_warning = (
                f"La salida se registró hace {elapsed}. Si el vehículo salió antes, "
                "escribí la hora real de salida; si no, confirmá la entrada."
            )
            self.add_error(None, "Revisá la hora de salida antes de guardar la entrada.")

        return cleaned

    def is_quick_return(self):
        return timezone.now() - self.movement.departure_at < timedelta(minutes=QUICK_RETURN_MINUTES)

    def save(self):
        vehicle = self.movement.vehicle
        if self.cleaned_data.get("departure_at"):
            self.movement.departure_at = self.cleaned_data["departure_at"]
        self.movement.has_trash = bool(self.cleaned_data.get("has_trash"))
        self.movement.return_at = self.occurred_at or timezone.now()
        if self.movement.return_at < self.movement.departure_at:
            # Relojes desfasados entre equipos: la entrada nunca queda antes de la salida.
            self.movement.return_at = self.movement.departure_at
            self.movement.time_is_uncertain = True
        self.movement.notes = self.cleaned_data.get("notes", "")
        if vehicle.tracks_mileage and vehicle.uses_estimated_distance:
            self.movement.departure_km = None
            self.movement.return_km = self.cleaned_data["return_km"]
        elif vehicle.tracks_mileage:
            self.movement.return_km = self.cleaned_data["return_km"]
        else:
            self.movement.return_km = None
            self.movement.departure_km = None
        self.movement.full_clean()
        self.movement.save()
        sync_remittances(self.movement, self.cleaned_data.get("remittances", ""))

        if vehicle.uses_odometer and self.movement.return_km is not None:
            vehicle.current_km = self.movement.return_km
            vehicle.save(update_fields=["current_km", "updated_at"])

        from . import push
        push.movement_returned(self.movement)
        return self.movement


class MovementEditForm(MovementChipsMixin, MovementSuggestionsMixin, forms.Form):
    vehicle = forms.ModelChoiceField(label="Vehículo", queryset=Vehicle.objects.none())
    driver_name = ChipField(label="Chofer", max_length=120)
    destination = ChipField(label="Obra / destino", max_length=160, required=False)
    departure_at = forms.DateTimeField(
        label="Fecha y hora de salida",
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    return_at = forms.DateTimeField(
        label="Fecha y hora de entrada",
        required=False,
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    departure_km = forms.IntegerField(label="KM de salida", min_value=0, required=False)
    return_km = forms.IntegerField(label="KM de entrada", min_value=0, required=False)
    remittances = ChipField(remits=True,
        label="Remitos",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    is_toll = forms.BooleanField(
        label="Peaje",
        required=False,
        help_text="Marcá esta opción si el movimiento corresponde a un peaje.",
    )
    toll_load = forms.CharField(
        label="Carga",
        max_length=240,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ej.: vacío, busca bobina"}),
        help_text="Obligatorio cuando el movimiento corresponde a un peaje.",
    )
    has_trash = trash_field()
    notes = forms.CharField(
        label="Observación",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, movement, *args, **kwargs):
        self.movement = movement
        initial = kwargs.setdefault("initial", {})
        initial.setdefault("vehicle", movement.vehicle_id)
        initial.setdefault("driver_name", movement.driver_name)
        initial.setdefault("destination", movement.destination)
        initial.setdefault("departure_at", local_datetime_value(movement.departure_at))
        initial.setdefault("return_at", local_datetime_value(movement.return_at))
        initial.setdefault("departure_km", movement.departure_km)
        initial.setdefault("return_km", movement.return_km)
        initial.setdefault("remittances", remittances_to_text(movement))
        initial.setdefault("is_toll", movement.is_toll)
        initial.setdefault("toll_load", movement.toll_load)
        initial.setdefault("has_trash", movement.has_trash)
        initial.setdefault("notes", movement.notes)
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = Vehicle.objects.all().order_by("name")
        self.fields["departure_km"].widget.attrs.update({"min": "0", "step": "1", "inputmode": "numeric"})
        self.fields["return_km"].widget.attrs.update({"min": "0", "step": "1", "inputmode": "numeric"})
        if movement.vehicle.uses_estimated_distance:
            self.fields["departure_km"].widget = forms.HiddenInput()
            self.fields["return_km"].label = "KM recorridos estimados"
            self.fields["return_km"].help_text = "Este valor se suma directo como recorrido."
        elif not movement.vehicle.tracks_mileage:
            self.fields["departure_km"].widget = forms.HiddenInput()
            self.fields["return_km"].widget = forms.HiddenInput()

    def clean(self):
        cleaned = super().clean()
        vehicle = cleaned.get("vehicle")
        departure_at = cleaned.get("departure_at")
        return_at = cleaned.get("return_at")
        departure_km = cleaned.get("departure_km")
        return_km = cleaned.get("return_km")

        if departure_at and return_at and return_at < departure_at:
            self.add_error("return_at", "La entrada no puede ser anterior a la salida.")

        if not vehicle:
            return cleaned

        configured_toll = toll_worksite_for(vehicle, cleaned.get("destination", ""))
        changed_route = vehicle.pk != self.movement.vehicle_id or cleaned.get("destination", "") != self.movement.destination
        if configured_toll:
            cleaned["is_toll"] = True
        elif changed_route:
            cleaned["is_toll"] = False
        if cleaned.get("is_toll") and not cleaned.get("toll_load", "").strip():
            self.add_error("toll_load", "Completá la carga del peaje.")
        if not cleaned.get("is_toll"):
            cleaned["toll_load"] = ""

        other_open = Movement.objects.filter(vehicle=vehicle, return_at__isnull=True).exclude(pk=self.movement.pk)
        if return_at is None and other_open.exists():
            self.add_error("vehicle", "Este vehículo ya tiene otro viaje abierto.")

        if vehicle.tracks_mileage and vehicle.uses_estimated_distance:
            cleaned["departure_km"] = None
            if return_at and return_km is None:
                self.add_error("return_km", "Registrá los KM recorridos estimados.")
        elif vehicle.tracks_mileage:
            if departure_km is None:
                self.add_error("departure_km", "Registrá el KM de salida.")
            if return_at and return_km is None:
                self.add_error("return_km", "Registrá el KM de entrada.")
            if departure_km is not None and return_km is not None and return_km < departure_km:
                self.add_error("return_km", "El KM de entrada no puede ser menor al KM de salida.")
        else:
            cleaned["departure_km"] = None
            cleaned["return_km"] = None

        return cleaned

    def save(self, edited_by_name=""):
        old_vehicle = self.movement.vehicle
        vehicle = self.cleaned_data["vehicle"]
        self.movement.vehicle = vehicle
        self.movement.driver_name = self.cleaned_data["driver_name"].strip()
        self.movement.destination = self.cleaned_data.get("destination", "").strip()
        self.movement.departure_at = self.cleaned_data["departure_at"]
        self.movement.return_at = self.cleaned_data.get("return_at")
        self.movement.departure_km = self.cleaned_data.get("departure_km")
        self.movement.return_km = self.cleaned_data.get("return_km")
        self.movement.notes = self.cleaned_data.get("notes", "")
        self.movement.is_toll = self.cleaned_data.get("is_toll", False)
        self.movement.toll_load = self.cleaned_data.get("toll_load", "")
        self.movement.has_trash = bool(self.cleaned_data.get("has_trash"))
        if edited_by_name:
            self.movement.last_edited_by_name = edited_by_name
            self.movement.last_edited_at = timezone.now()
        self.movement.full_clean()
        self.movement.save()
        sync_remittances(self.movement, self.cleaned_data.get("remittances", ""))
        recalculate_vehicle_current_km(old_vehicle)
        if old_vehicle.pk != vehicle.pk:
            recalculate_vehicle_current_km(vehicle)
        return self.movement


class MovementTollForm(MovementChipsMixin, forms.Form):
    """Edición acotada para clasificar un movimiento existente como peaje."""

    is_toll = forms.BooleanField(
        label="Peaje",
        required=False,
        help_text="Al marcarlo, el movimiento se incorpora al historial de peajes.",
    )
    toll_load = forms.CharField(
        label="Carga",
        max_length=240,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ej.: ladrillo, busca bobina"}),
        help_text="Opcional.",
    )
    remittances = ChipField(remits=True,
        label="Remito",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Vacío si no tiene remito"}),
        help_text="Hasta 10 remitos, sin espacios ni comas. Sin remito, el PDF muestra S/R.",
    )

    def __init__(self, movement, *args, **kwargs):
        self.movement = movement
        initial = kwargs.setdefault("initial", {})
        initial.setdefault("is_toll", movement.is_toll)
        initial.setdefault("toll_load", movement.toll_load)
        initial.setdefault("remittances", remittances_to_text(movement))
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        if toll_worksite_for(self.movement.vehicle, self.movement.destination):
            cleaned["is_toll"] = True
        if cleaned.get("is_toll") and not cleaned.get("toll_load", "").strip():
            self.add_error("toll_load", "Completá la carga del peaje.")
        if not cleaned.get("is_toll"):
            cleaned["toll_load"] = ""
        return cleaned

    def save(self, edited_by_name=""):
        self.movement.is_toll = self.cleaned_data.get("is_toll", False)
        self.movement.toll_load = self.cleaned_data.get("toll_load", "")
        if edited_by_name:
            self.movement.last_edited_by_name = edited_by_name
            self.movement.last_edited_at = timezone.now()
        self.movement.save()
        sync_remittances(self.movement, self.cleaned_data.get("remittances", ""))
        return self.movement
