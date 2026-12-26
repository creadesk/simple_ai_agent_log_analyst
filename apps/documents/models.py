import uuid
from django.db import models
from apps.ingestion.models import FileAsset


class DocumentChunk(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.ForeignKey(FileAsset, on_delete=models.CASCADE, related_name="document_chunks")
    chunk_index = models.PositiveIntegerField()
    content = models.TextField()

    class Meta:
        ordering = ["asset", "chunk_index"]
        constraints = [models.UniqueConstraint(fields=["asset", "chunk_index"], name="uniq_document_chunk_index")]
