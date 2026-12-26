import uuid
from django.db import models
from apps.ingestion.models import FileAsset


class LogEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(FileAsset, on_delete=models.CASCADE, related_name="log_events")
    line_number = models.PositiveIntegerField()
    timestamp = models.DateTimeField(null=True, blank=True)
    severity = models.CharField(max_length=24, blank=True, db_index=True)
    message = models.TextField()

    class Meta:
        ordering = ["asset", "line_number"]
        constraints = [models.UniqueConstraint(fields=["asset", "line_number"], name="uniq_log_event_line_per_asset")]
        indexes = [models.Index(fields=["asset", "severity"])]
