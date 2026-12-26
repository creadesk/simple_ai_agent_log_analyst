import logging
from django.utils import timezone
from .models import AnalysisRun
from .tasks import run_analysis_task

logger = logging.getLogger(__name__)


def dispatch_analysis(run_id):
    try:
        run_analysis_task.delay(str(run_id))
        AnalysisRun.objects.filter(pk=run_id, status=AnalysisRun.Status.QUEUED).update(dispatched_at=timezone.now())
    except Exception:
        logger.exception("Could not enqueue analysis run %s", run_id)
