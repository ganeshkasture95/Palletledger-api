from django.urls import path

from . import views

urlpatterns = [
    path("warehouse/", views.WarehouseView.as_view(), name="warehouse"),
    path("locations/<str:code>/", views.LocationDetailView.as_view(), name="location-detail"),
    path("operations/load/", views.LoadView.as_view(), name="load"),
    path("operations/unload/", views.UnloadView.as_view(), name="unload"),
    path("shuttle/", views.ShuttleView.as_view(), name="shuttle"),
    path("dashboard/", views.DashboardView.as_view(), name="dashboard"),
    path("movements/", views.MovementListView.as_view(), name="movements"),
]
