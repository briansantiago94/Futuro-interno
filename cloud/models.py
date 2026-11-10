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
