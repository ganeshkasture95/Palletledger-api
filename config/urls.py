from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path


def health(request):
    """Readiness probe for the evaluator and the host: no auth, checks the DB connection."""
    connection.ensure_connection()
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
]

# Unexpected server errors return JSON in the API's error shape (only used when DEBUG is off).
handler500 = "config.views.server_error"
