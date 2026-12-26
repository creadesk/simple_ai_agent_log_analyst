from rest_framework import serializers
from apps.ingestion.models import FileAsset
from .models import (
    AnalysisCitation, AnalysisCorrelationGroup, AnalysisFinding, AnalysisRun, Hypothesis,
)


class AnalysisRequestSerializer(serializers.Serializer):
    question = serializers.CharField(max_length=4000)
    file_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=50)


class CitationSerializer(serializers.ModelSerializer):
    filename = serializers.CharField(source="asset.original_filename", read_only=True)

    class Meta:
        model = AnalysisCitation
        fields = ["asset", "filename", "source_kind", "locator"]


class HypothesisSerializer(serializers.ModelSerializer):
    class Meta:
        model = Hypothesis
        fields = ["id", "status", "resolution_notes", "created_at", "updated_at"]


class FindingSerializer(serializers.ModelSerializer):
    citations = CitationSerializer(many=True, read_only=True)
    hypothesis = serializers.SerializerMethodField()

    class Meta:
        model = AnalysisFinding
        fields = ["id", "kind", "severity", "title", "description", "confidence", "citations", "hypothesis"]

    def get_hypothesis(self, obj):
        try:
            hypothesis = obj.hypothesis
        except Hypothesis.DoesNotExist:
            return None
        return HypothesisSerializer(hypothesis).data


class CorrelationMemberSerializer(serializers.Serializer):
    asset_id = serializers.UUIDField(source="event.asset_id")
    filename = serializers.CharField(source="event.asset.original_filename")
    component = serializers.CharField(source="component.name", allow_null=True)
    line_number = serializers.IntegerField(source="event.line_number")
    severity = serializers.CharField(source="event.severity")
    timestamp = serializers.DateTimeField(source="event.timestamp")


class CorrelationGroupSerializer(serializers.ModelSerializer):
    members = CorrelationMemberSerializer(many=True, read_only=True)

    class Meta:
        model = AnalysisCorrelationGroup
        fields = ["id", "window_start", "window_end", "component_count", "related_dependency_count", "summary", "members"]


class AnalysisRunSerializer(serializers.ModelSerializer):
    findings = FindingSerializer(many=True, read_only=True)
    correlations = CorrelationGroupSerializer(many=True, read_only=True)
    file_ids = serializers.PrimaryKeyRelatedField(source="files", many=True, read_only=True)

    class Meta:
        model = AnalysisRun
        fields = ["id", "environment", "component", "file_ids", "question", "summary", "status", "provider_name", "model_name", "error_message", "created_at", "started_at", "completed_at", "findings", "correlations"]


class HypothesisUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Hypothesis.Status.choices, required=False)
    resolution_notes = serializers.CharField(max_length=4000, required=False, allow_blank=True)

    def validate(self, attrs):
        hypothesis = self.instance
        next_status = attrs.get("status", hypothesis.status)
        transitions = {
            Hypothesis.Status.PROPOSED: {Hypothesis.Status.INVESTIGATING, Hypothesis.Status.CONFIRMED, Hypothesis.Status.REFUTED, Hypothesis.Status.REJECTED},
            Hypothesis.Status.INVESTIGATING: {Hypothesis.Status.CONFIRMED, Hypothesis.Status.REFUTED, Hypothesis.Status.REJECTED},
            Hypothesis.Status.CONFIRMED: set(), Hypothesis.Status.REFUTED: set(), Hypothesis.Status.REJECTED: set(),
        }
        if next_status != hypothesis.status and next_status not in transitions[hypothesis.status]:
            raise serializers.ValidationError({"status": "Dieser Statuswechsel ist nicht zulässig."})
        return attrs
