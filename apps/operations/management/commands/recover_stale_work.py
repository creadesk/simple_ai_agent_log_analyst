from django.core.management.base import BaseCommand
from apps.operations.recovery import recover_stale_work


class Command(BaseCommand):
    help = "Requeue worker jobs that exceeded their configured time limit."

    def handle(self, *args, **options):
        result = recover_stale_work()
        self.stdout.write(self.style.SUCCESS(str(result)))
