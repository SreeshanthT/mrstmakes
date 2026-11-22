import logging

from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission

OWNER = "Owner"
PRODUCTION = "Production"
PACKING = "Packing"
SUPPORT = "Support"
ROLES = (OWNER, PRODUCTION, PACKING, SUPPORT)
ANY = "any"  # any logged-in staff user


class RolePermission(BasePermission):
    """
    A view declares roles_by_action, for example:

        roles_by_action = {"list": ANY, "create": {OWNER}, "*": {OWNER}}

    The Owner role (and superusers) may always call everything that is declared.
    An action that is not declared and has no "*" entry is refused.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        roles_map = getattr(view, "roles_by_action", {})
        action = getattr(view, "action", None) or request.method.lower()
        roles = roles_map.get(action, roles_map.get("*"))
        if roles is None:
            return False
        if user.is_superuser or roles == ANY:
            return True
        return user.groups.filter(name__in=set(roles) | {OWNER}).exists()



def context_is_owner(context) -> bool:
    """True when the serializer's request comes from the Owner. Cached in the context, so a list
    of rows costs one query. Without a request (internal use) costs are hidden."""
    if "_is_owner" not in context:
        user = getattr(context.get("request"), "user", None)
        context["_is_owner"] = bool(
            user is not None and user.is_authenticated
            and (user.is_superuser or user.groups.filter(name=OWNER).exists())
        )
    return context["_is_owner"]


class SignatureAuthentication(BaseAuthentication):
    """Signed webhooks carry no staff login. This never logs anyone in; it only makes a refused
    signature a proper 401 (DRF needs an authenticator with a WWW-Authenticate value for that)."""

    def authenticate(self, request):
        return None

    def authenticate_header(self, request):
        return "Signature"


class HookSignaturePermission(BasePermission):
    """The one exception to role checks: inbound hooks are allowed by a valid signature, checked
    by `view.verify_signature(request)` before the body is parsed or anything is stored."""

    def has_permission(self, request, view):
        try:
            return bool(view.verify_signature(request))
        except Exception:  # noqa: BLE001 - any doubt about the signature is a refusal ...
            # ... but a crash here is usually configuration (no carrier, no secret): every hook is
            # being refused, so tell the Owner instead of failing silently.
            logging.getLogger("apps.core.alerts").exception(
                "Owner alert: could not verify the signature of %s; all such hooks are refused", request.path
            )
            return False
