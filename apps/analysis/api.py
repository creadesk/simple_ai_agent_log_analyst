import logging
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ingestion.models import FileAsset
from apps.infrastructure.api import OrganizationScopedView, paginated_response
from apps.infrastructure.models import AuditEvent, Membership
from .dispatch import dispatch_analysis
from .models import AnalysisRun, Hypothesis
from .serializers import AnalysisRequestSerializer, AnalysisRunSerializer, HypothesisUpdateSerializer

logger = logging.getLogger(__name__)


class AnalysisListCreateView(OrganizationScopedView):
    write_roles = {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.ANALYST}

    def get(self, request, organization_id):
        org, _ = self.get_organization(request, organization_id)
        runs = org.analysis_runs.select_related("environment", "component").prefetch_related("files", "findings__citations__asset", "findings__hypothesis", "correlations__members__event__asset", "correlations__members__component")
        return paginated_response(request, runs, AnalysisRunSerializer)

    def post(self, request, organization_id):
        org, role = self.get_organization(request, organization_id)
        self.ensure_writer(role)
        serializer = AnalysisRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data["file_ids"]
        assets = list(FileAsset.objects.filter(organization=org, id__in=ids, status=FileAsset.Status.COMPLETED, content_expired_at__isnull=True).select_related("environment", "component"))
        if len(assets) != len(set(ids)):
            raise ValidationError({"file_ids": "Alle Dateien müssen verarbeitet sein, Inhalte verfügbar haben und zur Organisation gehören."})
        environments = {asset.environment_id for asset in assets}
        if len(environments) != 1:
            raise ValidationError({"file_ids": "Alle ausgewählten Dateien müssen zur selben Umgebung gehören."})
        component_ids = {asset.component_id for asset in assets if asset.component_id}
        component_id = next(iter(component_ids)) if len(component_ids) == 1 else None
        with transaction.atomic():
            run = AnalysisRun.objects.create(
                organization=org, environment_id=next(iter(environments)), component_id=component_id,
                requested_by=request.user, question=serializer.validated_data["question"],
            )
            run.files.set(assets)
            AuditEvent.objects.create(organization=org, actor=request.user, action="analysis.requested", resource_type="analysis.analysisrun", resource_id=str(run.id), metadata={"file_count": len(assets)})
            transaction.on_commit(lambda: dispatch_analysis(run.id))
        return Response(AnalysisRunSerializer(run).data, status=status.HTTP_202_ACCEPTED)


class AnalysisDetailView(OrganizationScopedView):
    def get(self, request, organization_id, run_id):
        org, _ = self.get_organization(request, organization_id)
        run = get_object_or_404(org.analysis_runs.select_related("environment", "component").prefetch_related("files", "findings__citations__asset", "findings__hypothesis", "correlations__members__event__asset", "correlations__members__component"), pk=run_id)
        return Response(AnalysisRunSerializer(run).data)


class HypothesisUpdateView(OrganizationScopedView):
    write_roles = {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.ANALYST}

    def patch(self, request, organization_id, run_id, hypothesis_id):
        org, role = self.get_organization(request, organization_id)
        self.ensure_writer(role)
        hypothesis = get_object_or_404(
            Hypothesis.objects.select_related("finding", "finding__run"),
            pk=hypothesis_id, finding__run_id=run_id, finding__run__organization=org,
        )
        serializer = HypothesisUpdateSerializer(hypothesis, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for field, value in serializer.validated_data.items():
            setattr(hypothesis, field, value)
        hypothesis.updated_by = request.user
        hypothesis.save()
        AuditEvent.objects.create(
            organization=org, actor=request.user, action="hypothesis.updated",
            resource_type="analysis.hypothesis", resource_id=str(hypothesis.id),
            metadata={"status": hypothesis.status},
        )
        return Response({"id": str(hypothesis.id), "status": hypothesis.status, "resolution_notes": hypothesis.resolution_notes})
