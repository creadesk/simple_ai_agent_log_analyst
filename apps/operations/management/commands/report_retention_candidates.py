from django.core.management.base import BaseCommand
from apps.operations.retention import report_retention_candidates


class Command(BaseCommand):
    help = "Report data beyond configured retention age without deleting it."

    def handle(self, *args, **options):
        result = report_retention_candidates()
        self.stdout.write(self.style.WARNING(str(result)))
