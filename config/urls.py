from django.contrib import admin
from django.http import JsonResponse
from django.db import connection
from django.urls import include, path


def health(_request):
    return JsonResponse({"status": "ok"})


def readiness(_request):
    try:
        connection.ensure_connection()
    except Exception:
        return JsonResponse({"status": "unavailable", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ready", "database": "ok"})


urlpatterns = [
    path("health/", health, name="health"),
    path("ready/", readiness, name="readiness"),
    path("admin/", admin.site.urls),
    path("", include("apps.webui.urls")),
    path("api/v1/", include("apps.infrastructure.urls")),
]
