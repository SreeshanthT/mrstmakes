from django.contrib.auth import authenticate
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.views import APIView

from . import audit
from .exceptions import DomainError
from . import services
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
