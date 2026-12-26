from decimal import Decimal
from datetime import timedelta
import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analysis.models import AnalysisCitation, AnalysisCorrelationGroup, AnalysisFinding, AnalysisRun, Hypothesis
from apps.analysis.providers import ProviderResult, RulesProvider
from apps.analysis.service import execute_analysis
from apps.ingestion.models import FileAsset
from apps.infrastructure.models import AuditEvent, Component, Environment, Membership, Organization, Relationship
from apps.logs.models import LogEvent


class CaptureProvider:
    name = "capture-test"
    model = "test-v1"

    def __init__(self):
        self.question = None
        self.sources = None

    def analyze(self, question, sources):
        self.question = question
        self.sources = sources
        return ProviderResult(
            "Eine maskierte Analyse.",
            [{
                "kind": "fact", "severity": "high", "title": "Fehler erkannt",
                "description": "Ein Fehler wurde protokolliert.", "confidence": 0.99,
                "source_refs": [sources[0]["ref"], "not-a-real-source"],
            }],
            self.name, self.model,
        )


class AnalysisTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="analyst", password="test-pass")
        self.org = Organization.objects.create(name="Ops Analysis", slug="ops-analysis")
        Membership.objects.create(organization=self.org, user=self.user, role=Membership.Role.ANALYST)
        self.environment = Environment.objects.create(organization=self.org, name="Production", slug="production")
        self.asset = FileAsset.objects.create(
            organization=self.org, environment=self.environment, uploaded_by=self.user,
            kind=FileAsset.Kind.LOG, original_filename="application.log", storage_key="unused/test.log",
            size_bytes=50, sha256="a" * 64, status=FileAsset.Status.COMPLETED,
        )
        self.event = LogEvent.objects.create(
            asset=self.asset, line_number=12, severity="ERROR",
            message="password=topsecret alex@example.com service failed",
        )
        self.run = AnalysisRun.objects.create(
            organization=self.org, environment=self.environment, requested_by=self.user,
            question="Why did password=topsecret fail for alex@example.com?",
        )
        self.run.files.add(self.asset)

    def test_analysis_masks_sensitive_context_and_persists_citation(self):
        provider = CaptureProvider()
        run = execute_analysis(self.run.id, provider=provider)
        self.assertEqual(run.status, AnalysisRun.Status.COMPLETED)
        combined = provider.question + " " + provider.sources[0]["text"]
        self.assertNotIn("topsecret", combined)
        self.assertNotIn("alex@example.com", combined)
        finding = AnalysisFinding.objects.get(run=run)
        citation = AnalysisCitation.objects.get(finding=finding)
        self.assertEqual(citation.asset_id, self.asset.id)
        self.assertEqual(citation.source_kind, "log_line")
        self.assertEqual(citation.locator, "12")
        self.assertEqual(finding.confidence, Decimal("0.990"))
        self.assertEqual(finding.citations.count(), 1)

    def test_rules_provider_marks_root_cause_as_unconfirmed(self):
        run = execute_analysis(self.run.id, provider=RulesProvider())
        self.assertEqual(run.status, AnalysisRun.Status.COMPLETED)
        self.assertIn("Ursache", run.summary)
        self.assertTrue(run.findings.filter(kind=AnalysisFinding.Kind.HYPOTHESIS).exists())

    @override_settings(AI_PROVIDER="openai_compatible", AI_EXTERNAL_ENABLED=True, AI_MASK_SENSITIVE_DATA=False)
    def test_external_provider_is_blocked_without_masking(self):
        run = execute_analysis(self.run.id, provider=CaptureProvider())
        self.assertEqual(run.status, AnalysisRun.Status.FAILED)
        self.assertIn("Maskierung", run.error_message)

    def test_analysis_api_accepts_analyst_and_only_completed_org_files(self):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.post(
            f"/api/v1/organizations/{self.org.id}/analyses/",
            {"question": "Was zeigen diese Logs?", "file_ids": [str(self.asset.id)]},
            format="json",
        )
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.data["status"], "queued")
        self.assertEqual(AnalysisRun.objects.exclude(pk=self.run.pk).count(), 1)

    def test_masking_covers_authorization_and_aws_secret_values(self):
        from apps.analysis.masking import mask_sensitive_text
        masked = mask_sensitive_text("Authorization: Basic abcdef123 aws_secret_access_key=privatevalue")
        self.assertNotIn("abcdef123", masked)
        self.assertNotIn("privatevalue", masked)

    def test_cross_component_time_correlation_is_persisted_with_relationship_context(self):
        first_component = Component.objects.create(organization=self.org, environment=self.environment, name="api-01", component_type="api")
        second_component = Component.objects.create(organization=self.org, environment=self.environment, name="db-01", component_type="database")
        base_time = timezone.now()
        self.asset.component = first_component
        self.asset.save(update_fields=["component"])
        self.event.timestamp = base_time
        self.event.save(update_fields=["timestamp"])
        second_asset = FileAsset.objects.create(
            organization=self.org, environment=self.environment, component=second_component, uploaded_by=self.user,
            kind=FileAsset.Kind.LOG, original_filename="database.log", storage_key="unused/db.log",
            size_bytes=20, sha256="b" * 64, status=FileAsset.Status.COMPLETED,
        )
        LogEvent.objects.create(asset=second_asset, line_number=4, timestamp=base_time + timedelta(minutes=2), severity="ERROR", message="database timeout")
        self.run.files.add(second_asset)
        Relationship.objects.create(organization=self.org, source=first_component, target=second_component, relationship_type="depends_on")

        run = execute_analysis(self.run.id, provider=RulesProvider())
        self.assertEqual(run.status, AnalysisRun.Status.COMPLETED)
        group = AnalysisCorrelationGroup.objects.get(run=run)
        self.assertEqual(group.component_count, 2)
        self.assertEqual(group.related_dependency_count, 1)
        correlated = run.findings.get(title="Zeitlich korrelierte Ereignisse in mehreren Komponenten")
        self.assertEqual(correlated.citations.count(), 2)
        client = APIClient(); client.force_authenticate(self.user)
        detail = client.get(f"/api/v1/organizations/{self.org.id}/analyses/{run.id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.data["correlations"]), 1)
        self.assertEqual(len(detail.data["correlations"][0]["members"]), 2)

    def test_hypothesis_created_and_status_transition_is_audited(self):
        run = execute_analysis(self.run.id, provider=RulesProvider())
        hypothesis = Hypothesis.objects.get(finding__run=run)
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.patch(
            f"/api/v1/organizations/{self.org.id}/analyses/{run.id}/hypotheses/{hypothesis.id}/",
            {"status": "investigating", "resolution_notes": "Prüfe zuerst die abhängige Datenbank."},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        hypothesis.refresh_from_db()
        self.assertEqual(hypothesis.status, Hypothesis.Status.INVESTIGATING)
        self.assertEqual(hypothesis.updated_by_id, self.user.id)
        self.assertEqual(AuditEvent.objects.filter(action="hypothesis.updated", resource_id=str(hypothesis.id)).count(), 1)

    def test_rag_uses_only_indexed_sources_for_selected_files(self):
        from apps.knowledge.indexing import index_asset
        from apps.knowledge.models import VectorRecord
        index_asset(self.asset)
        self.assertEqual(VectorRecord.objects.filter(asset=self.asset).count(), 1)
        run = execute_analysis(self.run.id, provider=RulesProvider())
        self.assertEqual(run.status, AnalysisRun.Status.COMPLETED)
        citation = AnalysisCitation.objects.filter(finding__run=run, asset=self.asset).first()
        self.assertIsNotNone(citation)

    @override_settings(
        AI_EMBEDDING_PROVIDER="openai_compatible", AI_EXTERNAL_ENABLED=True,
        AI_MASK_SENSITIVE_DATA=True, AI_OPENAI_BASE_URL="https://api.example.test/v1",
        AI_OPENAI_API_KEY="test-key", AI_EMBEDDING_MODEL="embedding-test",
    )
    def test_external_embedding_input_is_masked(self):
        from services.embeddings.providers import OpenAICompatibleEmbeddingProvider

        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return json.dumps({"data": [{"index": 0, "embedding": [0.1, 0.2]}]}).encode()

        with patch("urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            vectors = OpenAICompatibleEmbeddingProvider().embed(["password=private-value user@example.com"])
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(vectors, [[0.1, 0.2]])
        self.assertNotIn("private-value", payload["input"][0])
        self.assertNotIn("user@example.com", payload["input"][0])

    @override_settings(AI_PROVIDER="openai_compatible", AI_EXTERNAL_ENABLED=True, AI_MASK_SENSITIVE_DATA=True)
    def test_external_context_pseudonymizes_component_names(self):
        component = Component.objects.create(organization=self.org, environment=self.environment, name="db-prod-01", component_type="database")
        self.asset.component = component
        self.asset.save(update_fields=["component"])
        self.event.message = "db-prod-01 rejected request from 10.1.2.3"
        self.event.save(update_fields=["message"])
        provider = CaptureProvider()
        run = execute_analysis(self.run.id, provider=provider)
        self.assertEqual(run.status, AnalysisRun.Status.COMPLETED)
        self.assertEqual(provider.sources[0]["component"], "component-1")
        self.assertNotIn("db-prod-01", provider.sources[0]["text"])
        self.assertNotIn("10.1.2.3", provider.sources[0]["text"])
