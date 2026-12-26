import logging
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from apps.analysis.models import AnalysisRun
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.analysis.dispatch import dispatch_analysis
from apps.ingestion.dispatch import dispatch_job

logger = logging.getLogger(__name__)


def recover_stale_work(now=None):
    now = now or timezone.now()
    ingestion_before = now - timedelta(minutes=max(1, settings.INGESTION_STALE_AFTER_MINUTES))
    analysis_before = now - timedelta(minutes=max(1, settings.ANALYSIS_STALE_AFTER_MINUTES))
    job_ids, run_ids = [], []
    with transaction.atomic():
        jobs = ProcessingJob.objects.select_for_update().filter(status=ProcessingJob.Status.RUNNING, started_at__lt=ingestion_before)
        for job in jobs.select_related("asset"):
            if job.asset.status == FileAsset.Status.EXPIRED:
                continue
            job.status = ProcessingJob.Status.PENDING
            job.started_at = None
            job.dispatched_at = None
            job.last_error = "Worker-Zeitlimit überschritten; Auftrag wird erneut verteilt."
            job.save(update_fields=["status", "started_at", "dispatched_at", "last_error"])
            FileAsset.objects.filter(pk=job.asset_id).update(status=FileAsset.Status.QUEUED, processing_error="")
            job_ids.append(job.id)
        runs = AnalysisRun.objects.select_for_update().filter(status=AnalysisRun.Status.RUNNING, started_at__lt=analysis_before)
        for run in runs:
            run.status = AnalysisRun.Status.QUEUED
            run.started_at = None
            run.dispatched_at = None
            run.error_message = "Worker-Zeitlimit überschritten; Analyse wird erneut verteilt."
            run.save(update_fields=["status", "started_at", "dispatched_at", "error_message"])
            run_ids.append(run.id)
    for job_id in job_ids:
        dispatch_job(job_id)
    for run_id in run_ids:
        dispatch_analysis(run_id)
    result = {"ingestion_requeued": len(job_ids), "analyses_requeued": len(run_ids)}
    logger.warning("Stale work recovery completed: %s", result)
    return result
