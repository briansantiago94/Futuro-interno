# Código implementado — 05/11/2026

Este documento reproduce el código final de los puntos modificados; los archivos del proyecto son la fuente activa.

## flota/forms.py — chip_values

```python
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
```

## flota/forms.py — ChipField

```python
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
```

## flota/forms.py — MovementChipsMixin

```python
class MovementChipsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "remittances" in self.fields and getattr(self, "movement", None):
            self.fields["remittances"].legacy_values = list(self.movement.remittances.values_list("number", flat=True))
```

## flota/forms.py — parse_remittances

```python
def parse_remittances(raw_value):
    return list(dict.fromkeys(item for item in chip_values(raw_value) if item))
```

## flota/forms.py — remittances_to_text

```python
def remittances_to_text(movement):
    return json.dumps([remittance.number for remittance in movement.remittances.all()], ensure_ascii=False)
```

## flota/forms.py — DepartureForm

```python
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

    class Meta:
        model = Movement
        fields = ["vehicle", "departure_km", "remittances", "notes"]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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
                "toll_load",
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
        if commit:
            movement.save()
            sync_remittances(movement, self.cleaned_data.get("remittances", ""))
            if movement.vehicle.uses_odometer and movement.departure_km is not None:
                movement.vehicle.current_km = movement.departure_km
                movement.vehicle.save(update_fields=["current_km", "updated_at"])
        return movement
```

## flota/forms.py — EntryCloseForm

```python
class EntryCloseForm(MovementChipsMixin, MileageWarningMixin, forms.Form):
    return_km = forms.IntegerField(label="KM de entrada", min_value=0, required=False)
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

    def __init__(self, movement, *args, **kwargs):
        self.movement = movement
        initial = kwargs.setdefault("initial", {})
        initial.setdefault("remittances", remittances_to_text(movement))
        initial.setdefault("notes", movement.notes)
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

        return cleaned

    def save(self):
        vehicle = self.movement.vehicle
        self.movement.return_at = timezone.now()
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

        return self.movement
```

## flota/forms.py — MovementEditForm

```python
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
```

## flota/forms.py — MovementTollForm

```python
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
```

## flota/models.py — toll_worksite_for

```python
def toll_worksite_for(vehicle, destination):
    """Obra cuyo nombre coincide con el destino y en la que esa patente paga peaje."""
    keys = {worksite_match_key(item) for item in str(destination or "").splitlines() if item.strip()}
    if not keys or not getattr(vehicle, "pk", None):
        return None
    for worksite in vehicle.toll_worksites.order_by("name"):
        if worksite_match_key(worksite.name) in keys:
            return worksite
    return None
```

## flota/models.py — Movement

```python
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
    notes = models.TextField("observación", blank=True)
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
```

## flota/views.py — movement_edit

```python
@require_app_user
def movement_edit(request, pk):
    movement = get_object_or_404(
        Movement.objects.select_related("vehicle").prefetch_related("remittances"),
        pk=pk,
    )
    if movement.is_deleted:
        messages.error(request, "Ese movimiento está marcado como borrado y no se puede editar.")
        return redirect(safe_next_url(request))
    form = MovementEditForm(movement, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = current_app_user(request)
        movement = form.save(edited_by_name=user.display_name)
        if not user.can_manage_all:
            notify_admins(
                user,
                "Movimiento editado",
                f"{user.display_name} editó un movimiento de {movement.vehicle.display_name}.",
                f"{reverse('history')}?vehicle={movement.vehicle_id}",
            )
        messages.success(request, f"Movimiento de {movement.vehicle.display_name} actualizado.")
        return redirect(safe_next_url(request))
    toll_rules = {}
    for worksite in WorkSite.objects.prefetch_related("toll_vehicles"):
        for vehicle in worksite.toll_vehicles.all():
            toll_rules.setdefault(str(vehicle.pk), []).append(worksite.name)
    return render(request, "flota/movement_form.html", {"form": form, "next_url": safe_next_url(request), "toll_rules": toll_rules})
```

## flota/views.py — full_history

```python
@require_app_user
def full_history(request):
    movements = Movement.objects.all()
    access_entries = AccessEntry.objects.all()

    selected_year = request.GET.get("year", "").strip()
    selected_month = request.GET.get("month", "").strip()
    selected_day = request.GET.get("day", "").strip()
    selected_vehicle = request.GET.get("vehicle", "").strip()
    selected_driver = request.GET.get("driver", "").strip()
    selected_worksite = request.GET.get("worksite", "").strip()
    selected_remittance = request.GET.get("remittance", "")
    if len(selected_remittance) > 80 or any(c.isspace() for c in selected_remittance) or "," in selected_remittance:
        return HttpResponseBadRequest("El remito admite hasta 80 caracteres, sin espacios ni comas.")

    year_value = parse_year_value(selected_year)
    month_value = parse_int(selected_month, minimum=1, maximum=12)
    day_value = parse_int(selected_day, minimum=1, maximum=31)
    vehicle_value = parse_int(selected_vehicle)
    selected_year = selected_year if year_value is not None else ""
    selected_month = selected_month if month_value is not None else ""
    selected_day = selected_day if day_value is not None else ""
    selected_vehicle = selected_vehicle if vehicle_value is not None else ""

    for field, value in (("year", year_value), ("month", month_value), ("day", day_value)):
        if value is not None:
            movements = movements.filter(**{f"departure_at__{field}": value})
            access_entries = access_entries.filter(**{f"entered_at__{field}": value})

    if vehicle_value is not None:
        movements = movements.filter(vehicle_id=vehicle_value)
        access_entries = access_entries.none()
    if selected_driver:
        movements = movements.filter(Q(driver_name__iexact=selected_driver) | Q(driver_name__istartswith=selected_driver + "\n") | Q(driver_name__iendswith="\n" + selected_driver) | Q(driver_name__icontains="\n" + selected_driver + "\n"))
        access_entries = access_entries.filter(driver_name__iexact=selected_driver)
    if selected_worksite:
        movements = movements.filter(Q(destination__iexact=selected_worksite) | Q(destination__istartswith=selected_worksite + "\n") | Q(destination__iendswith="\n" + selected_worksite) | Q(destination__icontains="\n" + selected_worksite + "\n"))
        access_entries = access_entries.none()

    if selected_remittance:
        movements = movements.filter(remittances__number__icontains=selected_remittance).distinct()
        access_entries = access_entries.none()
    if request.resolver_match and request.resolver_match.url_name == "full_history_export":
        items = combined_activity(movements=movements, access_entries=access_entries)
        rows = [[timezone.localtime(item["departure_at"]).strftime("%d/%m/%Y %H:%M"),
                 item["vehicle_label"], item["driver_name"], item["destination"],
                 ", ".join(remit.number for remit in item["remittances"]) or "S/R", item["status_label"]]
                for item in items]
        return export_table_response(request, "Historial completo", "Remito: " + selected_remittance if selected_remittance else "Filtros seleccionados",
            ["Salida / ingreso", "Vehículo", "Choferes", "Destinos", "Remitos", "Estado"], rows, export_filename("historial-completo"))

    years = history_years(
        list(Movement.objects.dates("departure_at", "year")) + list(AccessEntry.objects.dates("entered_at", "year")),
        selected_year,
    )
    day_year = year_value or timezone.localdate().year
    day_month = month_value or 1
    days = range(1, monthrange(day_year, day_month)[1] + 1) if month_value else range(1, 32)
    page_obj = paginate(request, ActivityFeed(movements, access_entries))
    return render(
        request,
        "flota/full_history.html",
        {
            "activity_items": page_obj.object_list,
            "page_obj": page_obj,
            "years": years,
            "months": MONTHS,
            "days": days,
            "vehicles": Vehicle.objects.all().order_by("name", "identifier"),
            "drivers": FrequentDriver.objects.all().order_by("name"),
            "worksites": WorkSite.objects.all().order_by("name"),
            "selected_year": selected_year,
            "selected_month": selected_month,
            "selected_day": selected_day,
            "selected_vehicle": selected_vehicle,
            "selected_driver": selected_driver,
            "selected_worksite": selected_worksite,
            "selected_remittance": selected_remittance,
        },
    )
```

## flota/test_mejoras.py — MovementChipsTests

```python
class MovementChipsTests(LoginMixin, TestCase):
    def setUp(self):
        import json
        self.json = json.dumps
        self.vehicle = Vehicle.objects.create(name="Vehículo chips", identifier="CHIP-01", tracks_mileage=False)
        self.north = WorkSite.objects.create(name="Prueba Norte")
        self.south = WorkSite.objects.create(name="Prueba Sur")
        self.north.toll_vehicles.add(self.vehicle)
        self.south.toll_vehicles.add(self.vehicle)

    def departure(self, **changes):
        data = {"vehicle": self.vehicle.pk, "driver_custom": self.json(["Persona Uno", "Persona Dos"]),
                "destination_custom": self.json(["Prueba Norte", "Prueba Sur"]), "toll_load": "Vacío",
                "remittances": self.json(["R-1", "R-2"])}
        data.update(changes)
        return DepartureForm(data=data)

    def test_remittance_limits_and_invalid_characters(self):
        for values in ([str(n) for n in range(11)], ["R 1"], ["R,1"], ["R\t1"], ["R\n1"], ["R" * 81]):
            with self.subTest(values=values):
                form = self.departure(remittances=self.json(values))
                self.assertFalse(form.is_valid())
                self.assertIn("remittances", form.errors)
        form = self.departure(remittances=self.json([str(n) for n in range(10)]))
        self.assertTrue(form.is_valid(), form.errors)

    def test_multiple_destinations_count_one_toll_and_preserve_names(self):
        form = self.departure(destination_custom=self.json([" prueba   NORTE ", "Prueba Sur"]))
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.driver_name, "Persona Uno\nPersona Dos")
        self.assertEqual(movement.remittances.count(), 2)
        start, end = month_period(timezone.localdate().year, timezone.localdate().month)
        rows = toll_pdf_rows(start, end, [self.vehicle])
        self.assertEqual(len(rows), 1)
        from .reports import period_report
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            period_report(start, end)
        self.assertLessEqual(len(queries), 3)

    def test_load_required_and_removed_when_no_toll_destinations(self):
        form = self.departure(toll_load="")
        self.assertFalse(form.is_valid())
        self.assertIn("toll_load", form.errors)
        form = self.departure(destination_custom=self.json(["Destino libre"]))
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        self.assertFalse(movement.is_toll)
        self.assertEqual(movement.toll_load, "")

    def test_legacy_remittances_can_be_preserved_in_edit(self):
        from .forms import MovementTollForm
        from .models import MovementRemittance
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Chofer anterior", destination="Destino anterior")
        MovementRemittance.objects.create(movement=movement, number="ANTIGUO, CON ESPACIOS")
        form = MovementTollForm(movement, data={"remittances": self.json(["ANTIGUO, CON ESPACIOS"]), "toll_load": ""})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(movement.remittances.get().number, "ANTIGUO, CON ESPACIOS")
        form = MovementTollForm(movement, data={"remittances": self.json(["Nuevo, inválido"])})
        self.assertFalse(form.is_valid())

    def test_history_search_and_all_export_formats_share_filtered_rows(self):
        from django.urls import reverse
        from .models import MovementRemittance
        self.login()
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Persona Uno\nPersona Dos", destination="Prueba Norte\nPrueba Sur")
        MovementRemittance.objects.create(movement=movement, number="CHIP-123")
        MovementRemittance.objects.create(movement=movement, number="CHIP-124")
        other = Vehicle.objects.create(name="No incluido", identifier="CHIP-02", tracks_mileage=False)
        Movement.objects.create(vehicle=other, driver_name="Otra persona")
        url = reverse("full_history")
        response = self.client.get(url, {"remittance": "CHIP-12", "driver": "Persona Dos", "worksite": "Prueba Sur"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        for fmt in ["xlsx", "pdf", "docx", "print"]:
            with patch("flota.views.export_table_response", return_value=HttpResponse("ok")) as export:
                response = self.client.get(reverse("full_history_export"), {"remittance": "CHIP-12", "format": fmt})
                self.assertEqual(response.status_code, 200)
                rows = export.call_args.args[4]
                self.assertEqual(len(rows), 1)
                self.assertIn("CHIP-123", rows[0][4])
            response = self.client.get(reverse("full_history_export"), {"remittance": "CHIP-12", "format": fmt})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(url, {"remittance": "bad code"}).status_code, 400)

    def test_edit_recomputes_toll_and_toll_form_validates_load(self):
        from .forms import MovementEditForm, MovementTollForm, local_datetime_value
        form = self.departure()
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        toll = MovementTollForm(movement, data={"is_toll": "on", "toll_load": ""})
        self.assertFalse(toll.is_valid())
        edit = MovementEditForm(movement, data={"vehicle": self.vehicle.pk, "driver_name": self.json(["Uno", "Dos"]),
            "destination": self.json(["Libre"]), "departure_at": local_datetime_value(movement.departure_at),
            "remittances": self.json(["R-1"]), "is_toll": "on", "toll_load": "Vacío"})
        self.assertTrue(edit.is_valid(), edit.errors)
        edit.save()
        movement.refresh_from_db()
        self.assertFalse(movement.is_toll)
        self.assertEqual(movement.toll_load, "")

    def test_historical_single_remittance_with_newline_is_not_split(self):
        from .forms import MovementTollForm
        from .models import MovementRemittance
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Anterior", destination="Libre")
        legacy = "R-ANTIGUO\nCON NOTA"
        MovementRemittance.objects.bulk_create([MovementRemittance(movement=movement, number=legacy)])
        initial = MovementTollForm(movement).initial["remittances"]
        form = MovementTollForm(movement, data={"remittances": initial})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(movement.remittances.get().number, legacy)
```

## flota/migrations/0046_movement_multiple_names.py

```
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("flota", "0045_operation_json_response")]
    operations = [
        migrations.AlterField(model_name="movement", name="driver_name", field=models.TextField("conductor")),
        migrations.AlterField(model_name="movement", name="destination", field=models.TextField("obra/destino", blank=True)),
    ]

```

## flota/templates/flota/departure_form.html

```
{% extends "flota/base.html" %}
{% block title %}Registrar salida | Futuro Construcciones{% endblock %}
{% block content %}
<header class="page-heading">
    <div class="page-title">
        <a class="back-link" href="{% url 'index' %}">Portería</a>
        <h1>Registrar salida</h1>
        <p class="page-subtitle">Vehículo de la empresa que sale de la base.</p>
    </div>
</header>

<section class="form-panel">
    <form method="post" class="form-grid cols-2">
        {% csrf_token %}{% operation_token %}
        {% for field in form.hidden_fields %}{{ field }}{% endfor %}
        {% if form.toll_load.errors %}
            <div class="alert warning" role="alert" data-page-error>
                <strong class="alert-title">Falta la carga del peaje</strong>
                <p>{{ form.toll_load.errors|striptags }}</p>
            </div>
        {% endif %}
        {% if form.mileage_warning %}
            <div class="warning-strong" role="alert">
                <strong>Revisá el kilometraje</strong>
                <p>{{ form.mileage_warning }}</p>
            </div>
        {% endif %}
        {{ form.non_field_errors }}
        {% for field in form.visible_fields %}
            {% if field.name == "departure_km" %}
                <label class="field" id="departure-km-field">
                    <span>{{ field.label }}</span>
                    <div class="km-stepper">
                        {{ field }}
                        <div class="stepper-buttons">
                            <button class="button icon" type="button" data-step-km="-1" aria-label="Restar un kilómetro" title="Restar un kilómetro">−</button>
                            <button class="button icon" type="button" data-step-km="1" aria-label="Sumar un kilómetro" title="Sumar un kilómetro">+</button>
                        </div>
                    </div>
                    <small class="field-help" id="departure-km-mode" aria-live="polite">{{ field.help_text }}</small>
                    {{ field.errors }}
                </label>
                <p class="alert info" id="toll-rule-notice" role="status" hidden></p>
            {% else %}
                <label class="field{% if field.name == 'driver_custom' %} required{% endif %}">
                    <span>{{ field.label }}</span>
                    {{ field }}
                    {% if field.help_text %}<small class="field-help">{{ field.help_text }}</small>{% endif %}
                    {{ field.errors }}
                    {% if field.name == "driver_custom" %}{{ form.driver_choice.errors }}{% elif field.name == "destination_custom" %}{{ form.worksite_choice.errors }}{% endif %}
                </label>
            {% endif %}
        {% endfor %}
        <div class="form-actions">
            {% if form.mileage_warning %}
                <button class="button primary" type="submit" name="confirm_mileage" value="1">Confirmar kilometraje</button>
                <label class="button" for="id_departure_km">Corregir kilometraje</label>
            {% else %}
                <button class="button primary" type="submit">Guardar salida</button>
            {% endif %}
            <a class="button" href="{% url 'index' %}" data-dialog-close>Cancelar</a>
        </div>
        <dialog class="app-dialog toll-load-dialog" id="toll-load-dialog" aria-labelledby="toll-load-dialog-title">
            <h2 id="toll-load-dialog-title">Carga asociada al peaje</h2>
            <p>Esta salida corresponde a un peaje configurado.</p>
            <div class="detail-grid">
                <div><span>Vehículo</span><strong id="toll-dialog-vehicle">-</strong></div>
                <div><span>Obra</span><strong id="toll-dialog-worksite">-</strong></div>
            </div>
            <label class="field">
                <span>Carga</span>
                <input id="toll-load-dialog-input" type="text" maxlength="240" autocomplete="off" placeholder="Ej.: vacío, busca bobina">
                <small class="field-help">Este dato se guarda junto con la salida y después se puede editar desde Peajes.</small>
            </label>
            <div class="alert warning dialog-error" id="toll-load-dialog-error" role="alert" hidden>
                <strong class="alert-title">Completá la carga</strong>
                <p>No se puede registrar esta salida sin la carga del peaje.</p>
            </div>
            <div class="dialog-actions">
                <button class="button" type="button" id="toll-load-back">Volver</button>
                <button class="button primary" type="button" id="toll-load-accept">Aceptar</button>
            </div>
        </dialog>
    </form>
</section>
{{ vehicle_km_data|json_script:"vehicle-km-data" }}
{{ toll_rules|json_script:"toll-rules-data" }}
<script>
(() => {
    const vehicleKmData = JSON.parse(document.getElementById("vehicle-km-data").textContent);
    const tollRules = JSON.parse(document.getElementById("toll-rules-data").textContent);
    const form = document.querySelector(".form-panel form");
    const vehicleSelect = document.getElementById("id_vehicle");
    const worksiteSelect = document.getElementById("id_worksite_choice");
    const destinationInput = document.getElementById("id_destination_custom");
    const tollLoadInput = document.getElementById("id_toll_load");
    const tollNotice = document.getElementById("toll-rule-notice");
    const tollDialog = document.getElementById("toll-load-dialog");
    const tollDialogVehicle = document.getElementById("toll-dialog-vehicle");
    const tollDialogWorksite = document.getElementById("toll-dialog-worksite");
    const tollDialogInput = document.getElementById("toll-load-dialog-input");
    const tollDialogError = document.getElementById("toll-load-dialog-error");
    const tollDialogAccept = document.getElementById("toll-load-accept");
    const tollDialogBack = document.getElementById("toll-load-back");
    const departureKmInput = document.getElementById("id_departure_km");
    const departureKmField = document.getElementById("departure-km-field");
    const departureKmMode = document.getElementById("departure-km-mode");
    const departureKmHelp = departureKmMode ? departureKmMode.textContent : "";
    let departureKmEdited = false;
    let activeTollKey = "";
    let dismissedTollKey = "";

    function fillDepartureKm(forceFill) {
        const data = vehicleKmData[vehicleSelect.value];
        if (!data) {
            departureKmInput.disabled = false;
            departureKmField.classList.remove("muted-field");
            departureKmMode.textContent = departureKmHelp;
            return;
        }
        if (!data.tracks_mileage || data.uses_estimated_distance) {
            departureKmInput.value = "";
            departureKmInput.disabled = true;
            departureKmField.classList.add("muted-field");
            departureKmMode.textContent = data.uses_estimated_distance
                ? "Este vehículo carga los KM recorridos al registrar la entrada."
                : "Este vehículo no controla KM.";
            return;
        }
        departureKmInput.disabled = false;
        departureKmField.classList.remove("muted-field");
        departureKmMode.textContent = "Se completa con el último KM registrado. Corregilo si no coincide con el tablero.";
        if ((forceFill || !departureKmInput.value) && data.current_km !== null) {
            departureKmInput.value = data.current_km;
        }
    }

    // Misma comparación que el servidor: sin espacios sobrantes ni mayúsculas.
    const worksiteKey = (value) => (value || "").trim().split(/\s+/).join(" ").toLocaleLowerCase();

    function selectedDestination() {
        const custom = destinationInput?.value.trim();
        if (custom) return custom;
        const selected = worksiteSelect?.selectedOptions?.[0];
        return selected && selected.value ? selected.textContent.trim() : "";
    }

    function currentTollMatch() {
        const raw = selectedDestination();
        let destinations;
        try { destinations = raw.startsWith("[") ? JSON.parse(raw) : raw.split(/\r?\n/); }
        catch { destinations = []; }
        const keys = Array.isArray(destinations) ? destinations.map(worksiteKey) : [];
        const worksite = (tollRules[vehicleSelect.value] || []).find(name => keys.includes(worksiteKey(name)));
        if (!worksite) return null;
        const vehicleLabel = vehicleSelect.selectedOptions[0]?.textContent.trim() || "este vehículo";
        return { key: `${vehicleSelect.value}:toll`, vehicleLabel, worksite };
    }

    function clearTemporaryTollLoad() {
        if (tollLoadInput) tollLoadInput.value = "";
        if (tollDialogInput) tollDialogInput.value = "";
    }

    function updateTollNotice({ openPrompt = false } = {}) {
        const match = currentTollMatch();
        if (!match) {
            tollNotice.hidden = true;
            activeTollKey = "";
            dismissedTollKey = "";
            clearTemporaryTollLoad();
            return null;
        }
        if (activeTollKey && activeTollKey !== match.key) clearTemporaryTollLoad();
        activeTollKey = match.key;
        tollNotice.hidden = false;
        tollNotice.textContent = `Esta salida se va a marcar como peaje: en la obra ${match.worksite}, ${match.vehicleLabel} paga peaje.`;
        if (openPrompt && tollDialog && !tollLoadInput.value && dismissedTollKey !== match.key) openTollDialog();
        return match;
    }

    function openTollDialog() {
        const match = updateTollNotice();
        if (!match || !tollDialog) return;
        tollDialogVehicle.textContent = match.vehicleLabel;
        tollDialogWorksite.textContent = match.worksite;
        tollDialogInput.value = tollLoadInput.value;
        tollDialogError.hidden = true;
        tollDialog.showModal();
        tollDialogInput.focus();
    }

    function acceptTollLoad() {
        const value = tollDialogInput.value.trim();
        if (!value) {
            tollDialogError.hidden = false;
            tollDialogInput.focus();
            return;
        }
        tollLoadInput.value = value;
        dismissedTollKey = "";
        tollDialog.close("accepted");
    }

    if (vehicleSelect && destinationInput && tollNotice) {
        vehicleSelect.addEventListener("change", () => updateTollNotice({ openPrompt: true }));
        worksiteSelect?.addEventListener("change", () => updateTollNotice({ openPrompt: true }));
        destinationInput.addEventListener("input", () => updateTollNotice({ openPrompt: true }));
        destinationInput.addEventListener("change", () => updateTollNotice({ openPrompt: true }));
        updateTollNotice({ openPrompt: Boolean(tollLoadInput?.closest("form")?.querySelector("[data-page-error]")) });
    }

    tollDialogAccept?.addEventListener("click", acceptTollLoad);
    tollDialogInput?.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            acceptTollLoad();
        }
    });
    tollDialogBack?.addEventListener("click", () => {
        dismissedTollKey = activeTollKey;
        tollDialog.close("back");
    });
    form?.addEventListener("submit", (event) => {
        if (!departureKmEdited) fillDepartureKm(false);
        const match = updateTollNotice();
        if (!match || tollLoadInput.value.trim()) return;
        event.preventDefault();
        openTollDialog();
    });

    if (vehicleSelect && departureKmInput && departureKmField && departureKmMode) {
        vehicleSelect.addEventListener("change", () => {
            departureKmEdited = false;
            fillDepartureKm(true);
        });
        departureKmInput.addEventListener("input", () => { departureKmEdited = true; });
        const syncInitialKm = () => {
            if (!departureKmEdited) fillDepartureKm(false);
        };
        window.addEventListener("load", syncInitialKm);
        window.addEventListener("pageshow", syncInitialKm);
        fillDepartureKm(false);
        document.querySelectorAll("[data-step-km]").forEach((button) => {
            button.addEventListener("click", () => {
                if (departureKmInput.disabled) return;
                const current = Number(departureKmInput.value || 0);
                departureKmInput.value = Math.max(0, current + Number(button.dataset.stepKm));
            });
        });
    }
})();
</script>
{% endblock %}

```

## flota/templates/flota/full_history.html

```
{% extends "flota/base.html" %}
{% block title %}Historial completo | Futuro Construcciones{% endblock %}
{% block content %}
{% url 'full_history' as clear_url %}
{% url 'full_history_export' as export_url %}
<header class="page-heading">
    <div class="page-title">
        <p class="eyebrow">Portería</p>
        <h1>Historial completo</h1>
        <p class="page-subtitle">Salidas y entradas de la flota y accesos externos, del más reciente al más antiguo.</p>
    </div>
    <div class="actions">
        <a class="button primary" href="{% url 'departure_create' %}">Registrar salida</a>
        <a class="button" href="{% url 'entry_list' %}">Registrar entrada</a>
    </div>
</header>

<nav class="tabs" aria-label="Historiales">
    <a class="tab" href="{{ clear_url }}" aria-current="page">Todo</a>
    <a class="tab" href="{% url 'history' %}">Flota propia</a>
    {% if request.app_user.can_open_menus %}<a class="tab" href="{% url 'access_history' %}">Accesos externos</a>{% endif %}
</nav>

<section class="filters" aria-label="Filtros">
    <form method="get" class="filter-form">
        <label>Remito<input name="remittance" value="{{ selected_remittance }}" maxlength="80" data-remit-search placeholder="Código completo o parcial"></label>
        <button class="button" type="submit">Buscar</button>
        {% include "flota/_export_controls.html" with export_url=export_url %}
        <label>Año
            <select name="year">
                <option value="">Todos los años</option>
                {% for value in years %}<option value="{{ value }}"{% if selected_year == value|stringformat:"s" %} selected{% endif %}>{{ value }}</option>{% endfor %}
            </select>
        </label>
        <label>Mes
            <select name="month">
                <option value="">Todos los meses</option>
                {% for value, label in months %}<option value="{{ value }}"{% if selected_month == value|stringformat:"s" %} selected{% endif %}>{{ label }}</option>{% endfor %}
            </select>
        </label>
        <label>Día
            <select name="day">
                <option value="">Todos los días</option>
                {% for value in days %}<option value="{{ value }}"{% if selected_day == value|stringformat:"s" %} selected{% endif %}>{{ value }}</option>{% endfor %}
            </select>
        </label>
        <label>Vehículo
            <select name="vehicle">
                <option value="">Todos los vehículos</option>
                {% for vehicle in vehicles %}<option value="{{ vehicle.pk }}"{% if selected_vehicle == vehicle.pk|stringformat:"s" %} selected{% endif %}>{{ vehicle.display_name }}</option>{% endfor %}
            </select>
        </label>
        <label>Chofer
            <select name="driver">
                <option value="">Todos los choferes</option>
                {% for driver in drivers %}<option value="{{ driver.name }}"{% if selected_driver == driver.name %} selected{% endif %}>{{ driver.name }}</option>{% endfor %}
            </select>
        </label>
        <label>Obra
            <select name="worksite">
                <option value="">Todas las obras</option>
                {% for worksite in worksites %}<option value="{{ worksite.name }}"{% if selected_worksite == worksite.name %} selected{% endif %}>{{ worksite.name }}</option>{% endfor %}
            </select>
        </label>
        {% if selected_year or selected_month or selected_day or selected_vehicle or selected_driver or selected_worksite or selected_remittance %}
            <div class="filter-actions"><a class="button" href="{{ clear_url }}">Limpiar</a></div>
        {% endif %}
    </form>
    <p class="filter-note">
        {{ page_obj.paginator.count }} registro{{ page_obj.paginator.count|pluralize }}.
        {% if selected_vehicle or selected_worksite or selected_remittance %}Con vehículo u obra elegidos se muestran solo vehículos de la empresa.{% endif %}
    </p>
</section>

<section class="section" aria-label="Registros">
    {% if selected_year or selected_month or selected_day or selected_vehicle or selected_driver or selected_worksite or selected_remittance %}
        {% include "flota/activity_table.html" with activity_items=activity_items empty_title="No hay registros con estos filtros" empty_text="Probá con otro período, vehículo, chofer u obra." empty_action_url=clear_url empty_action_label="Limpiar filtros" %}
    {% else %}
        {% include "flota/activity_table.html" with activity_items=activity_items empty_title="Todavía no hay movimientos" empty_text="Las salidas, entradas y accesos externos van a aparecer acá." %}
    {% endif %}
    {% include "flota/_pagination.html" %}
</section>
{% endblock %}

```

## flota/templates/flota/movement_form.html

```
{% extends "flota/base.html" %}
{% block title %}Editar movimiento | Futuro Construcciones{% endblock %}
{% block content %}
<header class="page-heading">
    <div class="page-title">
        <a class="back-link" href="{{ next_url }}">Volver</a>
        <h1>Editar movimiento</h1>
        <p class="page-subtitle">{{ form.movement.vehicle.display_name }} · salida del {{ form.movement.departure_at|date:"d/m/Y H:i" }}</p>
    </div>
</header>

<section class="form-panel">
    <form method="post" class="form-grid cols-2">
        {% csrf_token %}{% operation_token %}
        <input type="hidden" name="next" value="{{ next_url }}">
        {% for field in form.hidden_fields %}{{ field }}{% endfor %}
        {{ form.non_field_errors }}
        {% for field in form.hidden_fields %}{{ field.errors }}{% endfor %}
        {% for field in form.visible_fields %}
            <label class="field{% if field.field.widget.input_type == 'checkbox' %} checkbox{% endif %}{% if field.name == 'destination' or field.name == 'remittances' or field.name == 'notes' %} span-all{% endif %}"{% if field.name == 'toll_load' %} data-toll-load-field{% endif %}>
                <span>{{ field.label }}</span>
                {{ field }}
                {% if field.help_text %}<small class="field-help">{{ field.help_text }}</small>{% elif field.name == 'return_at' %}<small class="field-help">Dejala vacía si el viaje sigue abierto.</small>{% endif %}
                {{ field.errors }}
            </label>
        {% endfor %}
        <div class="form-actions">
            <button class="button primary" type="submit">Guardar cambios</button>
            <a class="button" href="{{ next_url }}" data-dialog-close>Cancelar</a>
        </div>
    </form>
</section>
{{ toll_rules|json_script:"edit-toll-rules" }}
<script>
(() => {
    const tollCheck = document.getElementById("id_is_toll");
    const tollLoad = document.querySelector("[data-toll-load-field]");
    if (!tollCheck || !tollLoad) return;
    const rules = JSON.parse(document.getElementById("edit-toll-rules").textContent);
    const vehicle = document.getElementById("id_vehicle");
    const destination = document.getElementById("id_destination");
    const load = document.getElementById("id_toll_load");
    const key = value => value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
    const update = () => { tollLoad.hidden = !tollCheck.checked && !tollLoad.querySelector(".errorlist"); load.required = tollCheck.checked; };
    const routeChanged = () => {
        let values;
        try { values = destination.value.startsWith("[") ? JSON.parse(destination.value) : destination.value.split(/\r?\n/); }
        catch { values = []; }
        const keys = values.map(key);
        tollCheck.checked = (rules[vehicle.value] || []).some(name => keys.includes(key(name)));
        if (!tollCheck.checked) load.value = "";
        update();
    };
    vehicle.addEventListener("change", routeChanged);
    destination.addEventListener("change", routeChanged);
    tollCheck.addEventListener("change", update);
    update();
})();
</script>
{% endblock %}

```

## app.js — initializeChips

Se invoca antes de FuturoControls.initialize(root) en cada mejora de página, también después de navegación parcial.

```javascript
    const initializeChips = (root = doc) => {
        const restrictCode = (input) => {
            input.addEventListener("keydown", event => {
                if (event.key.length === 1 && /[\s,]/.test(event.key)) event.preventDefault();
            });
            input.addEventListener("input", () => { input.value = input.value.replace(/[\s,]/g, ""); });
            input.addEventListener("paste", event => {
                event.preventDefault();
                const text = event.clipboardData.getData("text").replace(/[\s,]/g, "");
                input.setRangeText(text, input.selectionStart, input.selectionEnd, "end");
                input.dispatchEvent(new Event("input", {bubbles: true}));
            });
        };
        root.querySelectorAll("[data-remit-search]").forEach(input => {
            if (input.dataset.codeReady) return;
            input.dataset.codeReady = "1";
            restrictCode(input);
        });
        root.querySelectorAll("[data-chips]").forEach(source => {
            if (source.dataset.chipsReady) return;
            source.dataset.chipsReady = "1";
            const remits = source.dataset.chips === "remits";
            let values;
            try { values = source.value.trim().startsWith("[") ? JSON.parse(source.value) : source.value.split(/\r?\n/); }
            catch { values = [source.value]; }
            if (!Array.isArray(values) || values.some(value => typeof value !== "string")) values = [];
            values = values.filter(value => value.trim());
            const box = document.createElement("span"); box.className = "chips-control";
            const list = document.createElement("span"); list.className = "chips-list";
            const row = document.createElement("span"); row.className = "chips-entry";
            const editor = document.createElement("input"); editor.type = "text";
            editor.id = `${source.id}-chip-editor`; editor.autocomplete = "off";
            const label = source.closest("label")?.querySelector("span")?.textContent || source.name;
            editor.setAttribute("aria-label", `Agregar ${label}`);
            const required = source.required; source.required = false; source.hidden = true;
            editor.maxLength = remits ? 80 : 160;
            const add = document.createElement("button"); add.type = "button"; add.textContent = "+";
            add.setAttribute("aria-label", `Agregar ${label}`);
            const message = document.createElement("span"); message.className = "chips-message"; message.setAttribute("aria-live", "polite");
            source.after(box); box.append(list, row, message); row.append(editor, add);
            if (source.dataset.suggestions) {
                const suggestions = document.createElement("datalist"); suggestions.id = `${source.id}-chip-options`;
                try { JSON.parse(source.dataset.suggestions).forEach(value => { const option = document.createElement("option"); option.value = value; suggestions.append(option); }); } catch { /* Lista vacía */ }
                editor.setAttribute("list", suggestions.id); box.append(suggestions);
            }
            if (remits) restrictCode(editor);
            const sync = (notify = true) => {
                source.value = JSON.stringify(values);
                list.replaceChildren();
                values.forEach((value, index) => {
                    const chip = document.createElement("span"); chip.className = "value-chip";
                    const text = document.createElement("span"); text.textContent = value;
                    const remove = document.createElement("button"); remove.type = "button"; remove.textContent = "×";
                    remove.setAttribute("aria-label", `Quitar ${value}`);
                    remove.addEventListener("click", () => { values.splice(index, 1); editor.hidden = false; message.textContent = ""; sync(); editor.focus(); });
                    chip.append(text, remove); list.append(chip);
                });
                add.disabled = remits && values.length >= 10;
                editor.disabled = add.disabled;
                editor.required = required && !values.length;
                if (notify) source.dispatchEvent(new Event("change", {bubbles: true}));
            };
            const commit = () => {
                if (editor.hidden) { editor.hidden = false; editor.focus(); return true; }
                const value = remits ? editor.value.toUpperCase() : editor.value.trim().replace(/\s+/g, " ");
                if (!value) return true;
                if (remits && (values.length >= 10 || value.length > 80 || /[\s,]/.test(value))) { message.textContent = "Hasta 10 remitos, sin espacios ni comas."; return false; }
                if (!values.includes(value)) values.push(value);
                editor.value = ""; editor.hidden = true; message.textContent = ""; sync(); return true;
            };
            editor.addEventListener("keydown", event => { if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); commit(); } });
            add.addEventListener("click", commit);
            source.form?.addEventListener("submit", event => {
                if (!editor.hidden && editor.value && !commit()) { event.preventDefault(); event.stopImmediatePropagation(); }
            }, true);
            sync(false);
        });
    };


```

## styles.css

```css
/* Listas editables de remitos, personas y destinos. */
.chips-control { display: flex; flex-direction: column; gap: .5rem; min-width: 0; }
.chips-list { display: flex; flex-wrap: wrap; gap: .4rem; }
.value-chip { display: inline-flex; align-items: center; gap: .4rem; padding: .25rem .6rem; border: 1px solid #a8bbc7; border-radius: 1rem; background: #edf3f7; color: #183245; max-width: 100%; }
.value-chip span { overflow-wrap: anywhere; }
.value-chip button, .chips-entry button { cursor: pointer; min-width: 36px; min-height: 36px; border: 0; border-radius: .5rem; font-size: 1.2rem; }
.chips-entry { display: flex; gap: .5rem; align-items: center; }
.chips-entry input { flex: 1; min-width: 0; }
.chips-entry input[hidden] { display: none; }
.chips-message { color: #9c2929; font-size: .9rem; }
[data-chips][hidden] { display: none; }

```

## Reportes y exportaciones

No fue necesario cambiar reports.py, pdf_exports.py ni _export_controls.html: reciben los mismos campos y relaciones. full_history comparte su consulta filtrada con la nueva ruta full_history_export; los controles apuntan a esa ruta para evitar que Buscar descargue archivos. Se conserva la precarga de remitos y vehículo.
