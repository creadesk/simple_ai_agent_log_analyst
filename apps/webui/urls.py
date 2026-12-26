from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from . import views

app_name = "webui"

urlpatterns = [
    path("login/", LoginView.as_view(template_name="webui/login.html", redirect_authenticated_user=True), name="login"),
    path("logout/", LogoutView.as_view(next_page="webui:login"), name="logout"),
    path("", views.home, name="home"),
    path("org/<uuid:organization_id>/", views.organization_dashboard, name="organization_dashboard"),
    path("org/<uuid:organization_id>/transfer/", views.organization_transfer, name="organization_transfer"),
    path("org/<uuid:organization_id>/environments/", views.environments, name="environments"),
    path("org/<uuid:organization_id>/environments/<uuid:environment_id>/edit/", views.environment_edit, name="environment_edit"),
    path("org/<uuid:organization_id>/environments/<uuid:environment_id>/delete/", views.environment_delete, name="environment_delete"),
    path("org/<uuid:organization_id>/components/", views.components, name="components"),
    path("org/<uuid:organization_id>/components/<uuid:component_id>/edit/", views.component_edit, name="component_edit"),
    path("org/<uuid:organization_id>/components/<uuid:component_id>/delete/", views.component_delete, name="component_delete"),
    path("org/<uuid:organization_id>/relationships/", views.relationships, name="relationships"),
    path("org/<uuid:organization_id>/relationships/<uuid:relationship_id>/edit/", views.relationship_edit, name="relationship_edit"),
    path("org/<uuid:organization_id>/relationships/<uuid:relationship_id>/delete/", views.relationship_delete, name="relationship_delete"),
    path("org/<uuid:organization_id>/files/", views.files, name="files"),
    path("org/<uuid:organization_id>/files/<uuid:asset_id>/", views.file_detail, name="file_detail"),
    path("org/<uuid:organization_id>/analyses/", views.analyses, name="analyses"),
    path("org/<uuid:organization_id>/analyses/<uuid:run_id>/", views.analysis_detail, name="analysis_detail"),
    path("org/<uuid:organization_id>/analyses/<uuid:run_id>/hypotheses/<uuid:hypothesis_id>/", views.hypothesis_update, name="hypothesis_update"),
]
