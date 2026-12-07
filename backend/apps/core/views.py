import datetime

from django.contrib.auth import authenticate
from django.utils import timezone
from rest_framework.authtoken.models import Token
from django.contrib.auth.models import Group, User
from django.db.models import Count, Q
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from . import audit
from .exceptions import DomainError
from .models import AuditLog
from . import dashboard, services
from . import users
from .serializers import (
    AuditLogSerializer, PasswordSerializer, RoleSerializer, UserCreateSerializer, UserSerializer,
    UserUpdateSerializer,
)
from .permissions import SIGNED_IN
from .roles import role_of


def permissions_of(user) -> list[str]:
    """Every permission the user has, as sorted "app_label.codename" strings (a superuser has all)."""
    if user.is_superuser:
        from django.contrib.auth.models import Permission

        return sorted(f"{a}.{c}" for a, c in Permission.objects.values_list("content_type__app_label", "codename"))
    return sorted(user.get_all_permissions())


def who(user) -> dict:
    return {"role": role_of(user), "is_superuser": user.is_superuser, "permissions": permissions_of(user)}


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
        return Response({"token": token.key, **who(user)})


class LogoutView(APIView):
    perms_by_action = {"*": SIGNED_IN}

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=204)


class MeView(APIView):
    perms_by_action = {"*": SIGNED_IN}

    def get(self, request):
        u = request.user
        return Response({"id": u.pk, "username": u.get_username(), **who(u)})


class SettingsView(APIView):
    """Owner-editable values (rates, costs, buffers). docs/06 "System and reports"."""

    perms_by_action = {"get": "core.view_setting", "patch": "core.change_setting"}

    def get(self, request):
        return Response(services.all_settings())

    def patch(self, request):
        return Response(services.update_settings(actor=request.user, changes=request.data))


class CalibrationView(APIView):
    """GET /settings/calibration/: whether the print profiles changed since the instant estimate was last
    calibrated (docs/06), for the Settings page's notice."""

    perms_by_action = {"get": "core.view_setting"}

    def get(self, request):
        from apps.production.calibration import calibration_status

        return Response({"lithophane": calibration_status("lithophane")})


class TariffListView(APIView):
    """GET, POST /settings/tariffs/: the electricity tariffs, newest first, and a new one (docs/06)."""

    # PUT, PATCH, DELETE: those who may change settings get 405 (a tariff is never changed), others 403
    perms_by_action = {"get": "core.view_setting", "post": "core.change_setting", "*": "core.change_setting"}

    def get(self, request):
        from django.utils import timezone

        from .models import ElectricityTariff
        from .serializers import tariff_answer
        from .tariff import tariff_at

        current = tariff_at(timezone.now())
        rows = ElectricityTariff.objects.prefetch_related("slots").order_by("-effective_from")
        return Response([tariff_answer(t, current.pk if current else None) for t in rows])

    def post(self, request):
        from .serializers import TariffCreateSerializer, tariff_answer
        from .tariff import create_tariff

        data = TariffCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        tariff = create_tariff(actor=request.user, effective_from=v["effective_from"], note=v["note"],
                               slots=[(s["start"], s["end"], s["rate_per_kwh"]) for s in v["slots"]])
        return Response(tariff_answer(tariff), status=201)


class TariffDetailView(APIView):
    perms_by_action = {"get": "core.view_setting", "*": "core.change_setting"}

    def get(self, request, pk):
        from django.shortcuts import get_object_or_404
        from django.utils import timezone

        from .models import ElectricityTariff
        from .serializers import tariff_answer
        from .tariff import tariff_at

        current = tariff_at(timezone.now())
        return Response(tariff_answer(get_object_or_404(ElectricityTariff, pk=pk), current.pk if current else None))


class AuditLogView(ListAPIView):
    """Who changed what and when. Read only: audit_log is append-only (only GET is offered)."""

    serializer_class = AuditLogSerializer
    perms_by_action = {"*": "core.view_auditlog"}  # writes then get 405, users without the permission 403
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
        # IST days, both ends included (#353)
        days = {}
        for name in ("from", "to"):
            if params.get(name):
                try:
                    days[name] = datetime.date.fromisoformat(params[name])
                except ValueError:
                    raise DomainError("validation_error", "Some inputs are not valid", {name: ["Use YYYY-MM-DD."]},
                                      status_code=400) from None
        if "from" in days and "to" in days and days["from"] > days["to"]:
            raise DomainError("validation_error", "Some inputs are not valid", {"from": ["After 'to'."]},
                              status_code=400)
        if "from" in days:
            qs = qs.filter(occurred_at__gte=_ist_midnight(days["from"]))
        if "to" in days:
            qs = qs.filter(occurred_at__lt=_ist_midnight(days["to"] + datetime.timedelta(days=1)))
        return qs


def _ist_midnight(day):
    """The start of `day` in the shop's time zone (IST), as an aware datetime."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


class AuditTablesView(APIView):
    """GET /audit/tables/: the tables with audit rows, for the audit screen's filter (#353)."""

    perms_by_action = {"get": "core.view_auditlog"}

    def get(self, request):
        names = AuditLog.objects.order_by("table_name").values_list("table_name", flat=True).distinct()
        return Response(list(names))


class DashboardView(APIView):
    """What to print, pack and reorder; each section needs its own permission (docs/06 "System and reports")."""

    perms_by_action = {"get": SIGNED_IN}

    def get(self, request):
        user = request.user
        if not user.is_superuser and not user.get_all_permissions():
            raise DomainError("no_role", "This account has no staff role", status_code=403)
        return Response({"role": role_of(user), **dashboard.dashboard_for(user)})


class UserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Staff logins (docs/06 "Users and roles"). Rules live in core/users.py."""

    queryset = User.objects.prefetch_related("groups").order_by("-is_active", "username")
    serializer_class = UserSerializer
    search_fields = ["username", "first_name", "last_name", "email"]
    perms_by_action = {
        "list": "auth.view_user", "retrieve": "auth.view_user", "create": "auth.add_user",
        "partial_update": "auth.change_user", "set_password": "auth.change_user",
        "deactivate": "auth.change_user", "reactivate": "auth.change_user",
    }

    def _answer(self, user, status=200):
        user = User.objects.prefetch_related("groups").get(pk=user.pk)
        return Response(UserSerializer(user).data, status=status)

    def create(self, request):
        data = UserCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._answer(users.create_user(actor=request.user, **data.validated_data), status=201)

    def partial_update(self, request, pk=None):
        data = UserUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._answer(users.update_user(actor=request.user, user_id=pk, **data.validated_data))

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        data = PasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._answer(users.set_password(actor=request.user, user_id=pk, **data.validated_data))

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        return self._answer(users.set_active(actor=request.user, user_id=pk, active=False))

    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        return self._answer(users.set_active(actor=request.user, user_id=pk, active=True))


class RolesView(ListAPIView):
    """The roles (groups) a user can be given, with what each allows."""

    serializer_class = RoleSerializer
    perms_by_action = {"*": "auth.view_user"}
    pagination_class = None
    filter_backends = []

    def get_queryset(self):
        return (Group.objects.annotate(users=Count("user", filter=Q(user__is_active=True)))
                .prefetch_related("permissions__content_type").order_by("name"))
