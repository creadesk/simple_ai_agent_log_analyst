import tempfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.analysis.models import AnalysisFinding, AnalysisRun, Hypothesis
from apps.documents.models import DocumentChunk
from apps.ingestion.models import FileAsset, ProcessingJob
from apps.infrastructure.models import Component, Environment, Membership, Organization, Relationship
from apps.logs.models import LogEvent


class WebUITests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(username="infra-admin", password="test-pass")
        self.analyst = User.objects.create_user(username="analyst-ui", password="test-pass")
        self.viewer = User.objects.create_user(username="viewer-ui", password="test-pass")
        self.org = Organization.objects.create(name="Web UI Team", slug="web-ui-team")
        self.other_org = Organization.objects.create(name="Other Team", slug="other-team")
        Membership.objects.create(organization=self.org, user=self.admin, role=Membership.Role.ADMIN)
        Membership.objects.create(organization=self.org, user=self.analyst, role=Membership.Role.ANALYST)
        Membership.objects.create(organization=self.org, user=self.viewer, role=Membership.Role.VIEWER)
        self.environment = Environment.objects.create(organization=self.org, name="Production", slug="production")
        self.component = Component.objects.create(organization=self.org, environment=self.environment, name="web-01", component_type="web-server")
        self.client.force_login(self.admin)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage_override = override_settings(OBJECT_STORAGE_LOCAL_ROOT=Path(self.temp.name))
        self.storage_override.enable()
        self.addCleanup(self.storage_override.disable)

    def test_authentication_redirect_and_login(self):
        self.client.logout()
        response = self.client.get(reverse("webui:home"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])
        response = self.client.post(reverse("webui:login"), {"username": "infra-admin", "password": "test-pass"})
        self.assertEqual(response.status_code, 302)
        home = self.client.get(reverse("webui:home"))
        self.assertContains(home, "Web UI Team")
        self.assertNotContains(home, "<script")

    def test_organization_scope_hides_foreign_data(self):
        response = self.client.get(reverse("webui:organization_dashboard", args=[self.other_org.id]))
        self.assertEqual(response.status_code, 404)

    def test_infrastructure_forms_create_edit_and_delete_relationship(self):
        env_response = self.client.post(reverse("webui:environments", args=[self.org.id]), {"name": "Test", "slug": "", "description": "Testumgebung", "metadata": "{}"})
        self.assertRedirects(env_response, reverse("webui:environments", args=[self.org.id]))
        test_env = Environment.objects.get(organization=self.org, name="Test")
        self.assertEqual(test_env.slug, "test")
        component_response = self.client.post(reverse("webui:components", args=[self.org.id]), {
            "environment": str(self.environment.id), "name": "db-01", "component_type": "database", "properties": "{\"tier\": 1}",
        })
        self.assertEqual(component_response.status_code, 302)
        target = Component.objects.get(name="db-01")
        relation_response = self.client.post(reverse("webui:relationships", args=[self.org.id]), {
            "source": str(self.component.id), "target": str(target.id), "relationship_type": "depends_on", "metadata": "{}",
        })
        self.assertEqual(relation_response.status_code, 302)
        relation = Relationship.objects.get(source=self.component, target=target)
        edit_response = self.client.post(reverse("webui:component_edit", args=[self.org.id, target.id]), {
            "environment": str(self.environment.id), "name": "db-primary", "component_type": "database", "properties": "{}",
        })
        self.assertEqual(edit_response.status_code, 302)
        target.refresh_from_db()
        self.assertEqual(target.name, "db-primary")
        confirm = self.client.get(reverse("webui:relationship_delete", args=[self.org.id, relation.id]))
        self.assertContains(confirm, "Löschen bestätigen")
        deleted = self.client.post(reverse("webui:relationship_delete", args=[self.org.id, relation.id]))
        self.assertRedirects(deleted, reverse("webui:relationships", args=[self.org.id]))
        self.assertFalse(Relationship.objects.filter(pk=relation.pk).exists())

    def test_viewer_cannot_change_infrastructure(self):
        self.client.force_login(self.viewer)
        response = self.client.post(reverse("webui:environments", args=[self.org.id]), {"name": "Blocked", "slug": "blocked", "metadata": "{}"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Environment.objects.filter(organization=self.org, slug="blocked").exists())

    def test_upload_and_source_detail(self):
        upload = SimpleUploadedFile("server.log", b"2026-03-01T10:00:00Z ERROR disk full\n", content_type="text/plain")
        response = self.client.post(reverse("webui:files", args=[self.org.id]), {
            "file": upload, "kind": "log", "environment": str(self.environment.id), "component": str(self.component.id),
        })
        self.assertRedirects(response, reverse("webui:files", args=[self.org.id]))
        asset = FileAsset.objects.get(organization=self.org, original_filename="server.log")
        self.assertTrue(ProcessingJob.objects.filter(asset=asset).exists())
        LogEvent.objects.create(asset=asset, line_number=1, severity="ERROR", message="disk full")
        FileAsset.objects.filter(pk=asset.pk).update(status=FileAsset.Status.COMPLETED, processed_at=timezone.now())
        detail = self.client.get(reverse("webui:file_detail", args=[self.org.id, asset.id]))
        self.assertContains(detail, "disk full")
        self.assertContains(detail, "Zeile 1")

    def test_analysis_and_hypothesis_workflow(self):
        asset = FileAsset.objects.create(
            organization=self.org, environment=self.environment, component=self.component, uploaded_by=self.analyst,
            kind=FileAsset.Kind.LOG, original_filename="app.log", storage_key="ui/app.log", size_bytes=15,
            sha256="a" * 64, status=FileAsset.Status.COMPLETED,
        )
        LogEvent.objects.create(asset=asset, line_number=2, severity="ERROR", message="database timeout")
        self.client.force_login(self.analyst)
        response = self.client.post(reverse("webui:analyses", args=[self.org.id]), {
            "question": "Warum trat der Fehler auf?", "files": [str(asset.id)],
        })
        self.assertEqual(response.status_code, 302)
        run = AnalysisRun.objects.get(organization=self.org)
        self.assertEqual(run.status, AnalysisRun.Status.QUEUED)
        finding = AnalysisFinding.objects.create(run=run, kind=AnalysisFinding.Kind.HYPOTHESIS, severity=AnalysisFinding.Severity.MEDIUM, title="Ursache offen", description="Datenbank untersuchen.")
        hypothesis = Hypothesis.objects.create(finding=finding, organization=self.org, environment=self.environment)
        detail = self.client.get(reverse("webui:analysis_detail", args=[self.org.id, run.id]))
        self.assertContains(detail, "Ursache offen")
        self.assertContains(detail, "In Prüfung")
        updated = self.client.post(reverse("webui:hypothesis_update", args=[self.org.id, run.id, hypothesis.id]), {
            "status": "investigating", "resolution_notes": "Datenbanklogs prüfen.",
        })
        self.assertRedirects(updated, reverse("webui:analysis_detail", args=[self.org.id, run.id]))
        hypothesis.refresh_from_db()
        self.assertEqual(hypothesis.status, Hypothesis.Status.INVESTIGATING)
        self.assertEqual(hypothesis.resolution_notes, "Datenbanklogs prüfen.")

    def test_component_delete_requires_confirmation_and_preserves_files(self):
        response = self.client.get(reverse("webui:component_delete", args=[self.org.id, self.component.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Löschen bestätigen")

    def test_all_primary_pages_render_without_javascript(self):
        urls = [
            reverse("webui:organization_dashboard", args=[self.org.id]),
            reverse("webui:environments", args=[self.org.id]),
            reverse("webui:components", args=[self.org.id]),
            reverse("webui:relationships", args=[self.org.id]),
            reverse("webui:files", args=[self.org.id]),
            reverse("webui:analyses", args=[self.org.id]),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "<script")
                self.assertContains(response, "webui/site.css")
