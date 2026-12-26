import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.documents.models import DocumentChunk
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.ingestion.processing import process_job
from apps.infrastructure.models import Environment, Membership, Organization
from apps.logs.models import LogEvent
from services.storage import get_storage


class IngestionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="uploader", password="test-pass")
        self.org = Organization.objects.create(name="Ops", slug="ops")
        Membership.objects.create(organization=self.org, user=self.user, role=Membership.Role.ADMIN)
        self.environment = Environment.objects.create(organization=self.org, name="Production", slug="production")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.override = override_settings(OBJECT_STORAGE_LOCAL_ROOT=Path(self.tmp.name))
        self.override.enable()
        self.addCleanup(self.override.disable)

    def test_upload_is_stored_and_job_is_persisted(self):
        upload = SimpleUploadedFile("server.log", b"2026-03-01T10:00:00Z ERROR disk full\n", content_type="text/plain")
        response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/files/",
            {"file": upload, "kind": "log", "environment": str(self.environment.id)}, format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.data)
        asset = FileAsset.objects.get(pk=response.data["id"])
        self.assertEqual(asset.status, FileAsset.Status.QUEUED)
        self.assertEqual(asset.sha256, "e9b3293bca7c6d0e69d022b83d022650ce08318efd1d1c01bed28fd7f6c4cd87")
        self.assertEqual(ProcessingJob.objects.filter(asset=asset).count(), 1)

    def test_log_processing_extracts_timestamp_severity_and_message(self):
        content = b"2026-03-01T10:00:00Z ERROR disk full\nINFO started\n"
        key = "ops/log.test"
        size, digest = get_storage().save(key, SimpleUploadedFile("x.log", content))
        asset = FileAsset.objects.create(organization=self.org, environment=self.environment, uploaded_by=self.user, kind="log", original_filename="x.log", storage_key=key, size_bytes=size, sha256=digest)
        job = ProcessingJob.objects.create(asset=asset)
        process_job(job.id)
        job.refresh_from_db(); asset.refresh_from_db()
        self.assertEqual(job.status, ProcessingJob.Status.SUCCEEDED)
        self.assertEqual(asset.status, FileAsset.Status.COMPLETED)
        events = list(LogEvent.objects.filter(asset=asset).order_by("line_number"))
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].severity, "ERROR")
        self.assertEqual(events[0].message, "2026-03-01T10:00:00Z ERROR disk full")
        self.assertIsNotNone(events[0].timestamp)

    def test_document_processing_splits_text_into_bounded_chunks(self):
        content = ("system documentation " * 500).encode()
        key = "ops/doc.md"
        size, digest = get_storage().save(key, SimpleUploadedFile("guide.md", content))
        asset = FileAsset.objects.create(organization=self.org, environment=self.environment, uploaded_by=self.user, kind="document", original_filename="guide.md", storage_key=key, size_bytes=size, sha256=digest)
        job = ProcessingJob.objects.create(asset=asset)
        process_job(job.id)
        chunks = list(DocumentChunk.objects.filter(asset=asset))
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk.content) <= 4000 for chunk in chunks))

    def test_upload_rejects_foreign_environment(self):
        foreign = Organization.objects.create(name="Foreign", slug="foreign")
        other_environment = Environment.objects.create(organization=foreign, name="Prod", slug="prod")
        upload = SimpleUploadedFile("server.log", b"INFO test\n", content_type="text/plain")
        response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/files/",
            {"file": upload, "kind": "log", "environment": str(other_environment.id)}, format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(FileAsset.objects.count(), 0)

    def test_upload_rejects_unsupported_extension(self):
        upload = SimpleUploadedFile("server.exe", b"not allowed", content_type="application/octet-stream")
        response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/files/",
            {"file": upload, "kind": "log", "environment": str(self.environment.id)}, format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(FileAsset.objects.count(), 0)

    @override_settings(UPLOAD_MAX_BYTES=4)
    def test_upload_rejects_oversized_file(self):
        upload = SimpleUploadedFile("server.log", b"12345", content_type="text/plain")
        response = self.client.post(
            f"/api/v1/organizations/{self.org.id}/files/",
            {"file": upload, "kind": "log", "environment": str(self.environment.id)}, format="multipart",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(FileAsset.objects.count(), 0)
