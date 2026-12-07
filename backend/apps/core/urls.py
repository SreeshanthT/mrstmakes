from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

urlpatterns = [
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("me/", views.MeView.as_view()),
    path("settings/", views.SettingsView.as_view()),
    path("settings/calibration/", views.CalibrationView.as_view()),
    path("settings/tariffs/", views.TariffListView.as_view()),
    path("settings/tariffs/<int:pk>/", views.TariffDetailView.as_view()),
    path("audit/", views.AuditLogView.as_view()),
    path("audit/tables/", views.AuditTablesView.as_view()),
    path("dashboard/", views.DashboardView.as_view()),
    path("roles/", views.RolesView.as_view()),
]

router = DefaultRouter()
router.register("users", views.UserViewSet, basename="user")
urlpatterns += router.urls
