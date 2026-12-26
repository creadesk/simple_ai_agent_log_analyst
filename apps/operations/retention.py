import logging
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from apps.analysis.models import AnalysisRun
from apps.documents.models import DocumentChunk
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.knowledge.models import VectorRecord
from apps.logs.models import LogEvent
from apps.infrastructure.models import AuditEvent
from services.storage import get_storage

logger = logging.getLogger(__name__)


def _cutoff(now, key):
    days = max(0, int(settings.RETENTION_DAYS[key]))
    return now - timedelta(days=days)


def _delete_extracted(asset, expired_at):
    LogEvent.objects.filter(asset=asset).delete()
    DocumentChunk.objects.filter(asset=asset).delete()
    VectorRecord.objects.filter(asset=asset).delete()
    FileAsset.objects.filter(pk=asset.pk, content_expired_at__isnull=True).update(content_expired_at=expired_at)


def apply_retention(now=None):
    """Apply configured retention periods, preserving a minimal file tombstone for citations."""
    now = now or timezone.now()
    counts = {"extracted_assets": 0, "expired_raw_files": 0, "deleted_analysis_runs": 0, "deleted_audit_events": 0, "storage_errors": 0}

    extracted_assets = FileAsset.objects.filter(
        content_expired_at__isnull=True,
        status=FileAsset.Status.COMPLETED,
        processed_at__isnull=False,
        processed_at__lt=_cutoff(now, "extracted_content"),
    )
    for asset in extracted_assets.iterator(chunk_size=100):
        with transaction.atomic():
            _delete_extracted(asset, now)
            # Keep queued analyses from being dispatched without their evidence.
            AnalysisRun.objects.filter(files=asset, status=AnalysisRun.Status.QUEUED).update(
                status=AnalysisRun.Status.FAILED,
                error_message="Analysequelle ist abgelaufen, bevor die Analyse starten konnte.",
                completed_at=now,
            )
        counts["extracted_assets"] += 1

    storage = get_storage()
    raw_files = FileAsset.objects.filter(
        storage_key__isnull=False,
        uploaded_at__lt=_cutoff(now, "raw_files"),
    ).exclude(status=FileAsset.Status.EXPIRED)
    for asset in raw_files.iterator(chunk_size=100):
        try:
            storage.delete(asset.storage_key)
        except Exception:
            counts["storage_errors"] += 1
            logger.exception("Retention could not delete source object for file %s", asset.id)
            continue
        with transaction.atomic():
            _delete_extracted(asset, now)
            ProcessingJob.objects.filter(
                asset=asset, status__in=[ProcessingJob.Status.PENDING, ProcessingJob.Status.RUNNING],
            ).update(
                status=ProcessingJob.Status.FAILED,
                last_error="Quelldatei durch Aufbewahrungsfrist entfernt.",
                completed_at=now,
            )
            ProcessingJob.objects.filter(asset=asset).exclude(
                status__in=[ProcessingJob.Status.PENDING, ProcessingJob.Status.RUNNING],
            ).update(last_error="")
            FileAsset.objects.filter(pk=asset.pk).update(
                status=FileAsset.Status.EXPIRED,
                storage_key=None,
                original_filename=f"expired-{asset.pk}",
                media_type="",
                size_bytes=0,
                sha256=None,
                processing_error="",
                content_expired_at=now,
            )
            AuditEvent.objects.create(
                organization_id=asset.organization_id,
                actor=None,
                action="file.expired",
                resource_type="ingestion.fileasset",
                resource_id=str(asset.pk),
            )
        counts["expired_raw_files"] += 1

    old_runs = AnalysisRun.objects.filter(created_at__lt=_cutoff(now, "analysis_results")).exclude(
        status__in=[AnalysisRun.Status.QUEUED, AnalysisRun.Status.RUNNING],
    )
    counts["deleted_analysis_runs"] = old_runs.count()
    old_runs.delete()
    old_events = AuditEvent.objects.filter(created_at__lt=_cutoff(now, "audit_events"))
    counts["deleted_audit_events"] = old_events.count()
    old_events.delete()
    logger.info("Retention completed: %s", counts)
    return counts


def report_retention_candidates(now=None):
    """Report records beyond configured ages without deleting or modifying any data."""
    now = now or timezone.now()
    report = {
        "extracted_assets_due": FileAsset.objects.filter(
            content_expired_at__isnull=True,
            processed_at__isnull=False,
            processed_at__lt=_cutoff(now, "extracted_content"),
            status=FileAsset.Status.COMPLETED,
        ).count(),
        "raw_files_due": FileAsset.objects.filter(
            storage_key__isnull=False,
            uploaded_at__lt=_cutoff(now, "raw_files"),
        ).exclude(status=FileAsset.Status.EXPIRED).count(),
        "analysis_runs_due": AnalysisRun.objects.filter(created_at__lt=_cutoff(now, "analysis_results")).exclude(
            status__in=[AnalysisRun.Status.QUEUED, AnalysisRun.Status.RUNNING],
        ).count(),
        "audit_events_due": AuditEvent.objects.filter(created_at__lt=_cutoff(now, "audit_events")).count(),
        "mode": "report_only",
    }
    logger.info("Retention candidates reported: %s", report)
    return report
