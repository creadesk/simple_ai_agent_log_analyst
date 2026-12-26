import logging
import uuid
from pathlib import PurePath
from django.conf import settings
from django.db import transaction
from apps.infrastructure.models import AuditEvent
from services.storage import get_storage
from .dispatch import dispatch_job
from .models import FileAsset, ProcessingJob

logger = logging.getLogger(__name__)


def validate_upload(upload):
    filename = upload.name.replace("\\", "/").rsplit("/", 1)[-1]
    if not filename or filename in {".", ".."}:
        raise ValueError("Ungültiger Dateiname.")
    if upload.size > settings.UPLOAD_MAX_BYTES:
        raise ValueError(f"Datei überschreitet das Limit von {settings.UPLOAD_MAX_BYTES} Bytes.")
    extension = PurePath(filename).suffix.lower()
    if extension not in settings.UPLOAD_ALLOWED_EXTENSIONS:
        raise ValueError("Dateityp ist nicht zugelassen.")
    return filename[:255]


def create_file_asset(*, organization, user, environment, component, kind, upload):
    original_name = validate_upload(upload)
    asset_id = uuid.uuid4()
    extension = PurePath(original_name).suffix.lower()
    key = f"{organization.pk}/{asset_id}/{uuid.uuid4().hex}{extension}"
    storage = get_storage()
    size_bytes, digest = storage.save(key, upload)
    try:
        with transaction.atomic():
            asset = FileAsset.objects.create(
                id=asset_id, organization=organization, environment=environment, component=component,
                uploaded_by=user, kind=kind, original_filename=original_name, storage_key=key,
                media_type=(upload.content_type or "")[:160], size_bytes=size_bytes, sha256=digest,
            )
            job = ProcessingJob.objects.create(asset=asset)
            AuditEvent.objects.create(
                organization=organization, actor=user, action="file.uploaded",
                resource_type="ingestion.fileasset", resource_id=str(asset.id),
                metadata={"kind": asset.kind, "size_bytes": size_bytes},
            )
            transaction.on_commit(lambda: dispatch_job(job.id))
    except Exception:
        try:
            storage.delete(key)
        except Exception:
            logger.exception("Could not clean up uploaded object %s after database failure", key)
        raise
    return asset
