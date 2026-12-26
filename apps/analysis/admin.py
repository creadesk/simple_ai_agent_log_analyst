from django.contrib import admin
from .models import AnalysisCitation, AnalysisCorrelationGroup, AnalysisFinding, AnalysisRun, Hypothesis


@admin.register(AnalysisRun)
class AnalysisRunAdmin(admin.ModelAdmin):
    list_display = ("created_at", "organization", "environment", "status", "provider_name", "model_name")
    list_filter = ("status", "provider_name", "organization")
    readonly_fields = [field.name for field in AnalysisRun._meta.fields]


@admin.register(AnalysisFinding)
class AnalysisFindingAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "severity", "run")
    list_filter = ("kind", "severity")


@admin.register(Hypothesis)
class HypothesisAdmin(admin.ModelAdmin):
    list_display = ("finding", "status", "organization", "updated_at")
    list_filter = ("status", "organization")


admin.site.register(AnalysisCitation)
admin.site.register(AnalysisCorrelationGroup)
