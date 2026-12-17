from django.db import models
from django.utils import timezone
import uuid

class Configuration(models.Model):
    values = models.JSONField(default=dict)

class Provision(models.Model):
    completed_at = models.DateTimeField(default=timezone.now)

class LoginBucket(models.Model):
    key = models.CharField(max_length=64, unique=True)
    started_at = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveIntegerField(default=0)

class AdminGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey('flota.AppUser', on_delete=models.CASCADE)
    session_key = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)
    action = models.CharField(max_length=160)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)
    google_subject = models.CharField(max_length=255)

class AdminAudit(models.Model):
    actor = models.ForeignKey('flota.AppUser', on_delete=models.SET_NULL, null=True)
    target_id = models.PositiveBigIntegerField(null=True)
    action = models.CharField(max_length=160)
    google_subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

class Device(models.Model):
    """Equipo donde se abrió la web con un usuario. Lo identifica una llave aleatoria
    guardada en ese navegador o app (acá sólo su huella) y, en la app de escritorio,
    también el número de equipo de la PC (cifrado). Un administrador puede marcarlo como
    de confianza para un usuario común: ese equipo entra solo, sin contraseña."""
    KIND_APP, KIND_BROWSER = 'app', 'browser'
    token_hash = models.CharField(max_length=64, unique=True)
    hwid_hash = models.CharField(max_length=64, blank=True, default='')
    fp_hash = models.CharField(max_length=64, blank=True, default='')  # huella del hardware en el navegador
    kind = models.CharField(max_length=10, default=KIND_BROWSER)
    platform = models.CharField(max_length=40, blank=True, default='')
    first_seen = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now)
    last_user = models.ForeignKey('flota.AppUser', on_delete=models.SET_NULL, null=True, related_name='+')
    trusted_user = models.ForeignKey('flota.AppUser', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='trusted_devices')
    trusted_at = models.DateTimeField(null=True, blank=True)
    trusted_by = models.ForeignKey('flota.AppUser', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-last_seen']

    @property
    def code(self):
        """Número corto para reconocer el equipo: el del hardware de la PC (app) o la huella (navegador)."""
        base = (self.hwid_hash or self.fp_hash or self.token_hash)[:8].upper()
        return f'{base[:4]}-{base[4:]}'

    @property
    def bound(self):
        """Atado al hardware: sin esto no puede ser de confianza."""
        return bool(self.hwid_hash or self.fp_hash)

    @property
    def kind_label(self):
        return 'App de escritorio' if self.kind == self.KIND_APP else 'Navegador'
