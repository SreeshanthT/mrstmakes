from django.urls import path

from . import views

urlpatterns = [
    path("store/health/", views.HealthView.as_view(), name="store-health"),
    path("store/lithophane/options/", views.LithophaneOptionsView.as_view(), name="store-lithophane-options"),
]
