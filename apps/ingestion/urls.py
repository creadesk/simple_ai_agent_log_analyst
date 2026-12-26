from django.urls import path
from .api import FileListUploadView

urlpatterns = [path("organizations/<uuid:organization_id>/files/", FileListUploadView.as_view(), name="file-list-upload")]
