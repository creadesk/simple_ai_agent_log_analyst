import uuid
from django.conf import settings
from django.db import models
from apps.infrastructure.models import Organization, Environment, Component


class AnalysisRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued", "Wartet"
        RUNNING = "running", "In Analyse"
        COMPLETED = "completed", "Abgeschlossen"
        FAILED = "failed", "Fehlgeschlagen"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="analysis_runs")
    environment = models.ForeignKey(Environment, on_delete=models.PROTECT, related_name="analysis_runs")
    component = models.ForeignKey(Component, on_delete=models.SET_NULL, null=True, blank=True, related_name="analysis_runs")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="analysis_runs")
    files = models.ManyToManyField("ingestion.FileAsset", related_name="analysis_runs")
    question = models.TextField(max_length=4000)
    summary = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED, db_index=True)
    provider_name = models.CharField(max_length=80, blank=True)
    model_name = models.CharField(max_length=120, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "status"]), models.Index(fields=["organization", "created_at"])]


class AnalysisFinding(models.Model):
    class Kind(models.TextChoices):
        FACT = "fact", "Fakt"
        INFERENCE = "inference", "Schlussfolgerung"
        HYPOTHESIS = "hypothesis", "Hypothese"
        RECOMMENDATION = "recommendation", "Empfehlung"

    class Severity(models.TextChoices):
        INFO = "info", "Information"
        LOW = "low", "Niedrig"
        MEDIUM = "medium", "Mittel"
        HIGH = "high", "Hoch"
        CRITICAL = "critical", "Kritisch"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(AnalysisRun, on_delete=models.CASCADE, related_name="findings")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    severity = models.CharField(max_length=12, choices=Severity.choices, default=Severity.INFO)
    title = models.CharField(max_length=240)
    description = models.TextField()
    confidence = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-severity", "created_at"]


class AnalysisCitation(models.Model):
    class SourceKind(models.TextChoices):
        LOG_LINE = "log_line", "Logzeile"
        DOCUMENT_CHUNK = "document_chunk", "Dokumentabschnitt"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    finding = models.ForeignKey(AnalysisFinding, on_delete=models.CASCADE, related_name="citations")
    asset = models.ForeignKey("ingestion.FileAsset", on_delete=models.CASCADE, related_name="analysis_citations")
    source_kind = models.CharField(max_length=20, choices=SourceKind.choices)
    locator = models.CharField(max_length=80)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["finding", "asset", "source_kind", "locator"], name="uniq_analysis_citation")]


class AnalysisCorrelationGroup(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(AnalysisRun, on_delete=models.CASCADE, related_name="correlations")
    window_start = models.DateTimeField()
    window_end = models.DateTimeField()
    component_count = models.PositiveIntegerField()
    related_dependency_count = models.PositiveIntegerField(default=0)
    summary = models.TextField()
    events = models.ManyToManyField("logs.LogEvent", through="AnalysisCorrelationMember", related_name="analysis_correlations")

    class Meta:
        ordering = ["window_start"]


class AnalysisCorrelationMember(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.ForeignKey(AnalysisCorrelationGroup, on_delete=models.CASCADE, related_name="members")
    event = models.ForeignKey("logs.LogEvent", on_delete=models.CASCADE, related_name="correlation_memberships")
    component = models.ForeignKey(Component, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "event"], name="uniq_correlated_event_per_group")]


class Hypothesis(models.Model):
    class Status(models.TextChoices):
        PROPOSED = "proposed", "Vorgeschlagen"
        INVESTIGATING = "investigating", "In Prüfung"
        CONFIRMED = "confirmed", "Bestätigt"
        REFUTED = "refuted", "Widerlegt"
        REJECTED = "rejected", "Verworfen"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    finding = models.OneToOneField(AnalysisFinding, on_delete=models.CASCADE, related_name="hypothesis")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="hypotheses")
    environment = models.ForeignKey(Environment, on_delete=models.CASCADE, related_name="hypotheses")
    component = models.ForeignKey(Component, on_delete=models.SET_NULL, null=True, blank=True, related_name="hypotheses")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PROPOSED)
    resolution_notes = models.TextField(blank=True, max_length=4000)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
