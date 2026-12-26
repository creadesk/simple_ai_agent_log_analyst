import logging
from django.utils import timezone
from celery import shared_task
from apps.analysis.models import AnalysisRun
from apps.analysis.dispatch import dispatch_analysis
from apps.ingestion.models import ProcessingJob
from apps.ingestion.dispatch import dispatch_job
from .recovery import recover_stale_work
from .retention import apply_retention, report_retention_candidates

logger = logging.getLogger(__name__)


@shared_task(name="operations.dispatch_pending")
def dispatch_pending_work():
    jobs = list(ProcessingJob.objects.filter(status=ProcessingJob.Status.PENDING, dispatched_at__isnull=True).values_list("id", flat=True)[:1000])
    runs = list(AnalysisRun.objects.filter(status=AnalysisRun.Status.QUEUED, dispatched_at__isnull=True).values_list("id", flat=True)[:1000])
    for job_id in jobs:
        dispatch_job(job_id)
    for run_id in runs:
        dispatch_analysis(run_id)
    counts = {"ingestion_dispatched": len(jobs), "analyses_dispatched": len(runs)}
    logger.info("Pending work dispatched: %s", counts)
    return counts


@shared_task(name="operations.recover_stale")
def recover_stale_work_task():
    return recover_stale_work()


@shared_task(name="operations.report_retention_candidates")
def report_retention_candidates_task():
    return report_retention_candidates()


@shared_task(name="operations.apply_retention")
def apply_retention_task():
    return apply_retention()
