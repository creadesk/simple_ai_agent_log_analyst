import logging
from celery import shared_task
from .processing import process_job

logger = logging.getLogger(__name__)


@shared_task(name="ingestion.process_job", acks_late=True, reject_on_worker_lost=True, time_limit=5400, soft_time_limit=5100)
def process_ingestion_job(job_id):
    job = process_job(job_id)
    if job.status == "failed":
        logger.error("Ingestion job %s failed: %s", job.id, job.last_error)
    return {"job_id": str(job.id), "status": job.status}
