from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from apps.analysis.models import AnalysisRun
from apps.documents.models import DocumentChunk
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.infrastructure.models import Environment, Membership, Organization
from apps.logs.models import LogEvent
from apps.operations.recovery import recover_stale_work
from apps.operations.retention import report_retention_candidates


class OperationsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="ops", password="test-pass")
        self.org = Organization.objects.create(name="Ops", slug="ops-operations")
        Membership.objects.create(organization=self.org, user=self.user, role=Membership.Role.ADMIN)
        self.environment = Environment.objects.create(organization=self.org, name="Production", slug="prod")

    @override_settings(RETENTION_DAYS={"raw_files": 90, "extracted_content": 30, "analysis_results": 365, "audit_events": 365})
    def test_retention_report_is_read_only(self):
        old = timezone.now() - timedelta(days=40)
        asset = FileAsset.objects.create(organization=self.org, environment=self.environment, uploaded_by=self.user, kind="log", original_filename="old.log", storage_key="ops/old.log", size_bytes=10, sha256="f" * 64, status=FileAsset.Status.COMPLETED)
        FileAsset.objects.filter(pk=asset.pk).update(uploaded_at=old, processed_at=old)
        event = LogEvent.objects.create(asset=asset, line_number=1, severity="INFO", message="still retained")
        result = report_retention_candidates()
        self.assertEqual(result["extracted_assets_due"], 1)
        self.assertEqual(result["raw_files_due"], 0)
        self.assertEqual(result["mode"], "report_only")
        asset.refresh_from_db()
        self.assertEqual(asset.status, FileAsset.Status.COMPLETED)
        self.assertTrue(LogEvent.objects.filter(pk=event.pk).exists())

    @override_settings(INGESTION_STALE_AFTER_MINUTES=10, ANALYSIS_STALE_AFTER_MINUTES=10)
    def test_recovery_requeues_stale_work_and_dispatches(self):
        asset = FileAsset.objects.create(organization=self.org, environment=self.environment, uploaded_by=self.user, kind="log", original_filename="stuck.log", storage_key="ops/stuck.log", size_bytes=10, sha256="e" * 64, status=FileAsset.Status.PROCESSING)
        job = ProcessingJob.objects.create(asset=asset, status=ProcessingJob.Status.RUNNING, started_at=timezone.now() - timedelta(minutes=20))
        run = AnalysisRun.objects.create(organization=self.org, environment=self.environment, requested_by=self.user, question="stuck", status=AnalysisRun.Status.RUNNING, started_at=timezone.now() - timedelta(minutes=20))
        with patch("apps.operations.recovery.dispatch_job") as dispatch_job, patch("apps.operations.recovery.dispatch_analysis") as dispatch_analysis:
            result = recover_stale_work()
        job.refresh_from_db(); run.refresh_from_db(); asset.refresh_from_db()
        self.assertEqual(result, {"ingestion_requeued": 1, "analyses_requeued": 1})
        self.assertEqual(job.status, ProcessingJob.Status.PENDING)
        self.assertEqual(run.status, AnalysisRun.Status.QUEUED)
        self.assertEqual(asset.status, FileAsset.Status.QUEUED)
        dispatch_job.assert_called_once_with(job.id)
        dispatch_analysis.assert_called_once_with(run.id)
