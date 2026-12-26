from django.core.management.base import BaseCommand
from apps.ingestion.dispatch import dispatch_job
from apps.ingestion.models import ProcessingJob


class Command(BaseCommand):
    help = "Dispatch persisted ingestion jobs that are still pending."

    def handle(self, *args, **options):
        ids = list(ProcessingJob.objects.filter(status=ProcessingJob.Status.PENDING).values_list("id", flat=True))
        for job_id in ids:
            dispatch_job(job_id)
        self.stdout.write(self.style.SUCCESS(f"Dispatched {len(ids)} pending ingestion job(s)."))
