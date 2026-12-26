import logging
import uuid
from pathlib import PurePath

from django.db import transaction
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.ingestion.dispatch import dispatch_job
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.infrastructure.api import OrganizationScopedView, paginated_response
from apps.infrastructure.models import AuditEvent, Membership
from services.storage import get_storage
from .serializers import FileAssetSerializer, FileUploadSerializer

logger = logging.getLogger(__name__)


class FileListUploadView(OrganizationScopedView):
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request, organization_id):
        org, _ = self.get_organization(request, organization_id)
        assets = org.files.select_related("environment", "component", "job")
        return paginated_response(request, assets, FileAssetSerializer)

    def post(self, request, organization_id):
        org, role = self.get_organization(request, organization_id)
        self.ensure_writer(role)
        serializer = FileUploadSerializer(data=request.data, context={"organization": org})
        serializer.is_valid(raise_exception=True)
        upload = serializer.validated_data["file"]
        asset_id = uuid.uuid4()
        extension = PurePath(upload.safe_original_name).suffix.lower()
        key = f"{org.pk}/{asset_id}/{uuid.uuid4().hex}{extension}"
        storage = get_storage()
        size_bytes, digest = storage.save(key, upload)
        try:
            with transaction.atomic():
                asset = FileAsset.objects.create(
                    id=asset_id, organization=org, environment=serializer.validated_data["environment"],
                    component=serializer.validated_data.get("component"), uploaded_by=request.user,
                    kind=serializer.validated_data["kind"], original_filename=upload.safe_original_name,
                    storage_key=key, media_type=(upload.content_type or "")[:160],
                    size_bytes=size_bytes, sha256=digest,
                )
                job = ProcessingJob.objects.create(asset=asset)
                AuditEvent.objects.create(
                    organization=org, actor=request.user, action="file.uploaded",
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
        return Response(FileAssetSerializer(asset).data, status=status.HTTP_201_CREATED)
