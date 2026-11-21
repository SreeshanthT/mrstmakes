from django.urls import path

from . import views

urlpatterns = [
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("me/", views.MeView.as_view()),
    path("settings/", views.SettingsView.as_view()),
    path("audit/", views.AuditLogView.as_view()),
    path("dashboard/", views.DashboardView.as_view()),
]
