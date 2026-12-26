import logging
from celery import shared_task
from .service import execute_analysis

logger = logging.getLogger(__name__)


@shared_task(name="analysis.run", acks_late=True, reject_on_worker_lost=True, time_limit=1800, soft_time_limit=1500)
def run_analysis_task(run_id):
    run = execute_analysis(run_id)
    if run.status == "failed":
        logger.error("Analysis run %s failed: %s", run.id, run.error_message)
    return {"run_id": str(run.id), "status": run.status}
