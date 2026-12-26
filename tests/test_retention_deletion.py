import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.analysis.models import AnalysisCitation, AnalysisFinding, AnalysisRun, Hypothesis
from apps.documents.models import DocumentChunk
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.infrastructure.models import AuditEvent, Environment, Organization
from apps.knowledge.models import VectorRecord
from apps.logs.models import LogEvent
from apps.operations.retention import apply_retention
from services.storage import get_storage


RETENTION = {"raw_files": 90, "extracted_content": 30, "analysis_results": 365, "audit_events": 365}


class RetentionDeletionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="retention-admin", password="test-pass")
        self.org = Organization.objects.create(name="Retention Ops", slug="retention-ops")
        self.environment = Environment.objects.create(organization=self.org, name="Production", slug="prod")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(OBJECT_STORAGE_LOCAL_ROOT=Path(self.temp.name), RETENTION_DAYS=RETENTION)
        self.override.enable()
        self.addCleanup(self.override.disable)

    def create_old_asset(self, days=100):
        upload = SimpleUploadedFile("server.log", b"2026-03-01T10:00:00Z ERROR disk full\n")
        key = "retention/server.log"
        size, digest = get_storage().save(key, upload)
        asset = FileAsset.objects.create(
            organization=self.org, environment=self.environment, uploaded_by=self.user,
            kind=FileAsset.Kind.LOG, original_filename="server.log", storage_key=key,
            size_bytes=size, sha256=digest, status=FileAsset.Status.COMPLETED, processing_error="secret=cleanup-me",
        )
        FileAsset.objects.filter(pk=asset.pk).update(uploaded_at=timezone.now() - timedelta(days=days), processed_at=timezone.now() - timedelta(days=days))
        asset.refresh_from_db()
        return asset

    def test_expiration_deletes_blob_and_derived_data_but_keeps_citation_tombstone(self):
        asset = self.create_old_asset()
        event = LogEvent.objects.create(asset=asset, line_number=1, severity="ERROR", message="disk full")
        DocumentChunk.objects.create(asset=asset, chunk_index=0, content="runbook")
        VectorRecord.objects.create(organization=self.org, asset=asset, source_kind="log_line", locator="1", embedding=[0.1, 0.2], provider_name="test", model_name="test")
        job = ProcessingJob.objects.create(asset=asset, status=ProcessingJob.Status.PENDING)
        run = AnalysisRun.objects.create(organization=self.org, environment=self.environment, requested_by=self.user, question="What happened?")
        run.files.add(asset)
        finding = AnalysisFinding.objects.create(run=run, kind=AnalysisFinding.Kind.FACT, severity=AnalysisFinding.Severity.HIGH, title="Error", description="Disk full")
        citation = AnalysisCitation.objects.create(finding=finding, asset=asset, source_kind="log_line", locator="1")
        AuditEvent.objects.create(organization=self.org, action="file.uploaded", resource_type="ingestion.fileasset", resource_id=str(asset.id))

        result = apply_retention()

        asset.refresh_from_db(); job.refresh_from_db()
        self.assertEqual(result["expired_raw_files"], 1)
        self.assertEqual(result["extracted_assets"], 1)
        self.assertEqual(asset.status, FileAsset.Status.EXPIRED)
        self.assertIsNone(asset.storage_key)
        self.assertIsNone(asset.sha256)
        self.assertEqual(asset.original_filename, f"expired-{asset.id}")
        self.assertEqual(asset.processing_error, "")
        self.assertIsNotNone(asset.content_expired_at)
        self.assertEqual(job.status, ProcessingJob.Status.FAILED)
        self.assertFalse(LogEvent.objects.filter(pk=event.pk).exists())
        self.assertFalse(DocumentChunk.objects.filter(asset=asset).exists())
        self.assertFalse(VectorRecord.objects.filter(asset=asset).exists())
        self.assertTrue(AnalysisCitation.objects.filter(pk=citation.pk).exists())
        self.assertTrue(AnalysisRun.objects.filter(pk=run.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action="file.expired", resource_id=str(asset.id)).exists())
        self.assertFalse((Path(self.temp.name) / "retention/server.log").exists())

    def test_analysis_and_audit_records_expire_at_their_own_cutoffs(self):
        run = AnalysisRun.objects.create(organization=self.org, environment=self.environment, requested_by=self.user, question="old analysis")
        finding = AnalysisFinding.objects.create(run=run, kind=AnalysisFinding.Kind.HYPOTHESIS, severity=AnalysisFinding.Severity.MEDIUM, title="Cause", description="old hypothesis")
        hypothesis = Hypothesis.objects.create(finding=finding, organization=self.org, environment=self.environment)
        audit = AuditEvent.objects.create(organization=self.org, action="old", resource_type="test", resource_id="old")
        cutoff = timezone.now() - timedelta(days=400)
        AnalysisRun.objects.filter(pk=run.pk).update(created_at=cutoff, status=AnalysisRun.Status.COMPLETED)
        AuditEvent.objects.filter(pk=audit.pk).update(created_at=cutoff)

        result = apply_retention()

        self.assertEqual(result["deleted_analysis_runs"], 1)
        self.assertEqual(result["deleted_audit_events"], 1)
        self.assertFalse(AnalysisRun.objects.filter(pk=run.pk).exists())
        self.assertFalse(Hypothesis.objects.filter(pk=hypothesis.pk).exists())
        self.assertFalse(AuditEvent.objects.filter(pk=audit.pk).exists())

    def test_storage_error_preserves_raw_file_metadata_for_retry(self):
        asset = self.create_old_asset()
        storage = type("FailingStorage", (), {"delete": lambda self, key: (_ for _ in ()).throw(OSError("storage offline"))})()
        with patch("apps.operations.retention.get_storage", return_value=storage):
            result = apply_retention()
        asset.refresh_from_db()
        self.assertEqual(result["storage_errors"], 1)
        self.assertEqual(asset.status, FileAsset.Status.COMPLETED)
        self.assertEqual(asset.storage_key, "retention/server.log")
        self.assertIsNotNone(asset.content_expired_at)
