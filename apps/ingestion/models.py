import uuid
from django.conf import settings
from django.db import models
from apps.infrastructure.models import Component, Environment, Organization


class FileAsset(models.Model):
    class Kind(models.TextChoices):
        LOG = "log", "Log"
        DOCUMENT = "document", "Dokumentation"

    class Status(models.TextChoices):
        QUEUED = "queued", "Wartet"
        PROCESSING = "processing", "In Verarbeitung"
        COMPLETED = "completed", "Abgeschlossen"
        FAILED = "failed", "Fehlgeschlagen"
        EXPIRED = "expired", "Abgelaufen"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="files")
    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="files")
    component = models.ForeignKey(Component, on_delete=models.SET_NULL, null=True, blank=True, related_name="files")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="uploaded_files")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    original_filename = models.CharField(max_length=255)
    storage_key = models.CharField(max_length=512, unique=True, null=True, blank=True)
    media_type = models.CharField(max_length=160, blank=True)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64, db_index=True, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    processing_error = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    content_expired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        indexes = [models.Index(fields=["organization", "status"]), models.Index(fields=["organization", "uploaded_at"])]


class ProcessingJob(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Wartet"
        RUNNING = "running", "In Verarbeitung"
        SUCCEEDED = "succeeded", "Erfolgreich"
        FAILED = "failed", "Fehlgeschlagen"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.OneToOneField(FileAsset, on_delete=models.CASCADE, related_name="job")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True, db_index=True)
