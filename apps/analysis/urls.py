from django.urls import path
from .api import AnalysisDetailView, AnalysisListCreateView, HypothesisUpdateView

urlpatterns = [
    path("organizations/<uuid:organization_id>/analyses/", AnalysisListCreateView.as_view(), name="analysis-list-create"),
    path("organizations/<uuid:organization_id>/analyses/<uuid:run_id>/", AnalysisDetailView.as_view(), name="analysis-detail"),
    path("organizations/<uuid:organization_id>/analyses/<uuid:run_id>/hypotheses/<uuid:hypothesis_id>/", HypothesisUpdateView.as_view(), name="hypothesis-update"),
]
