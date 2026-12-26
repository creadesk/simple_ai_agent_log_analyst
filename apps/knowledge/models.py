import uuid
from django.db import models
from apps.infrastructure.models import Organization
from apps.ingestion.models import FileAsset


class VectorRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="vector_records")
    asset = models.ForeignKey(FileAsset, on_delete=models.CASCADE, related_name="vector_records")
    source_kind = models.CharField(max_length=20)
    locator = models.CharField(max_length=80)
    embedding = models.JSONField()
    provider_name = models.CharField(max_length=80)
    model_name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["asset", "source_kind", "locator"], name="uniq_vector_source_locator")]
        indexes = [models.Index(fields=["organization", "source_kind"]), models.Index(fields=["asset", "provider_name", "model_name"])]
