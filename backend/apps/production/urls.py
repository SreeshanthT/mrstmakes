from django.urls import path
from rest_framework.routers import DefaultRouter

from . import bridge, views

router = DefaultRouter()
router.register("batches", views.BatchViewSet, basename="batch")
router.register("runs", views.RunViewSet, basename="run")

urlpatterns = [
    path("bridge/printers/", bridge.BridgePrintersView.as_view()),
    path("bridge/status/", bridge.BridgeStatusView.as_view()),
    path("reports/waste/", views.WasteReportView.as_view()),
] + router.urls
