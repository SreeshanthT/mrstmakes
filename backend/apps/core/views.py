from django.contrib.auth import authenticate
from rest_framework.authtoken.models import Token
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import audit
from .exceptions import DomainError
from .models import AuditLog
from . import dashboard, services
from .serializers import AuditLogSerializer
from .permissions import ANY, OWNER, ROLES


def role_of(user) -> str | None:
    if user.is_superuser:
        return "Owner"
    names = set(user.groups.values_list("name", flat=True))
    for role in ROLES:
        if role in names:
            return role
    return None


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        user = authenticate(
            username=request.data.get("username", ""), password=request.data.get("password", "")
        )
        if user is None or not user.is_active:
            raise DomainError("bad_credentials", "Wrong username or password", status_code=401)
        token, _ = Token.objects.get_or_create(user=user)
        audit.log(user, "login", "auth_user", user.pk)
        return Response({"token": token.key, "role": role_of(user)})


class LogoutView(APIView):
    roles_by_action = {"*": ANY}

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=204)


class MeView(APIView):
    roles_by_action = {"*": ANY}

    def get(self, request):
        u = request.user
        return Response({"id": u.pk, "username": u.get_username(), "role": role_of(u)})


class SettingsView(APIView):
    """Owner-editable values (rates, costs, buffers). docs/06 "System and reports"."""

    roles_by_action = {"get": {OWNER}, "patch": {OWNER}}

    def get(self, request):
        return Response(services.all_settings())

    def patch(self, request):
        return Response(services.update_settings(actor=request.user, changes=request.data))


class AuditLogView(ListAPIView):
    """Who changed what and when. Read only: audit_log is append-only (only GET is offered)."""

    serializer_class = AuditLogSerializer
    roles_by_action = {"*": {OWNER}}  # the Owner gets 405 on writes, everyone else 403
    filter_backends = []  # explicit filters below; no free search over JSON

    def get_queryset(self):
        # ids follow insertion order, so -id is newest first without an index on occurred_at
        qs = AuditLog.objects.select_related("actor").order_by("-id")
        params = self.request.query_params
        if params.get("table"):
            qs = qs.filter(table_name=params["table"])
        if params.get("row"):
            qs = qs.filter(row_id=params["row"])
        if params.get("action"):
            qs = qs.filter(action=params["action"])
        if params.get("actor"):
            qs = qs.filter(actor__username=params["actor"])
        return qs


class DashboardView(APIView):
    """What to print, pack and reorder; each role sees its own sections (docs/06 "System and reports")."""

    roles_by_action = {"get": ANY}

    def get(self, request):
        role = role_of(request.user)
        if role is None:
            raise DomainError("no_role", "This account has no staff role", status_code=403)
        return Response(dashboard.dashboard_for(role))
