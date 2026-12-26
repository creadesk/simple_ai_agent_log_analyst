from django.urls import include, path
from .api import ComponentListCreateView, EnvironmentListCreateView, OrganizationListView, RelationshipListCreateView

urlpatterns = [
    path("organizations/", OrganizationListView.as_view(), name="organization-list"),
    path("organizations/<uuid:organization_id>/environments/", EnvironmentListCreateView.as_view(), name="environment-list-create"),
    path("organizations/<uuid:organization_id>/components/", ComponentListCreateView.as_view(), name="component-list-create"),
    path("organizations/<uuid:organization_id>/relationships/", RelationshipListCreateView.as_view(), name="relationship-list-create"),
    path("", include("apps.ingestion.urls")),
    path("", include("apps.analysis.urls")),
]
