import logging
from django.utils import timezone
from .models import ProcessingJob
from .tasks import process_ingestion_job

logger = logging.getLogger(__name__)


def dispatch_job(job_id):
    try:
        process_ingestion_job.delay(str(job_id))
        ProcessingJob.objects.filter(pk=job_id, status=ProcessingJob.Status.PENDING).update(dispatched_at=timezone.now())
    except Exception:
        # The database row stays pending and can be dispatched after broker recovery.
        logger.exception("Could not enqueue ingestion job %s", job_id)
