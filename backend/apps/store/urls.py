from django.urls import path

from . import views

urlpatterns = [
    path("store/health/", views.HealthView.as_view(), name="store-health"),
]
