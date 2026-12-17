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

class TrustedDevice(models.Model):
    """Equipo de confianza: esa PC entra sola con un usuario común, sin contraseña.

    En el equipo queda una llave aleatoria (cookie protegida); acá sólo su huella SHA-256.
    Lo habilita un administrador verificado con Google, sentado en ese mismo equipo."""
    user = models.ForeignKey('flota.AppUser', on_delete=models.CASCADE, related_name='trusted_devices')
    name = models.CharField(max_length=80)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey('flota.AppUser', on_delete=models.SET_NULL, null=True, related_name='+')
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
