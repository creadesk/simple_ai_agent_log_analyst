from django.core.management.base import BaseCommand
from apps.analysis.dispatch import dispatch_analysis
from apps.analysis.models import AnalysisRun


class Command(BaseCommand):
    help = "Dispatch persisted analysis runs that are still queued."

    def handle(self, *args, **options):
        ids = list(AnalysisRun.objects.filter(status=AnalysisRun.Status.QUEUED).values_list("id", flat=True))
        for run_id in ids:
            dispatch_analysis(run_id)
        self.stdout.write(self.style.SUCCESS(f"Dispatched {len(ids)} queued analysis run(s)."))
