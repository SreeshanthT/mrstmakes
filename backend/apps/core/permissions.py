import logging

from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission

SIGNED_IN = "signed_in"  # any active, signed-in staff user (/me/, logout, dashboard)
VIEW_COSTS = "core.view_costs"


class RolePermission(BasePermission):
    """
    A view declares the Django permission each action needs, for example:

        perms_by_action = {"list": "catalog.view_printer", "create": "catalog.add_printer"}

    A value can also be a tuple (all are needed) or SIGNED_IN. "*" is the fallback for actions not
    listed. An action with no entry is refused. Superusers pass every check (Django's has_perm).
    Roles are groups that hold permissions (apps/core/roles.py), so a role is changed without code.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        perms_map = getattr(view, "perms_by_action", {})
        action = getattr(view, "action", None) or request.method.lower()
        needed = perms_map.get(action, perms_map.get("*"))
        if needed is None:
            return False
        if needed == SIGNED_IN:
            return True
        return user.has_perms((needed,) if isinstance(needed, str) else tuple(needed))


class PublicStorePermission(BasePermission):
    """The public store API (docs/06): customers do not log in. Allowed only on views that also set
    `public_store = True`, so putting this class on any other view by mistake still refuses it."""

    def has_permission(self, request, view):
        return getattr(view, "public_store", False) is True


def has_perm_in_context(context, perm: str) -> bool:
    """True when the serializer's request user has `perm`. Cached in the context, so a list of rows
    costs one lookup. Without a request (internal use) the answer is False, so costs stay hidden."""
    cache = context.setdefault("_perms", {})
    if perm not in cache:
        user = getattr(context.get("request"), "user", None)
        cache[perm] = bool(user is not None and user.is_authenticated and user.has_perm(perm))
    return cache[perm]


def can_see_costs(context) -> bool:
    return has_perm_in_context(context, VIEW_COSTS)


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


def crud_perms(app_label: str, model: str, *, read_only=False) -> dict:
    """perms_by_action entries for the standard actions: view for list/detail, add for create,
    change for update. There is no delete anywhere (rows are made inactive): DELETE answers 405 to
    users who may change the row, 403 to everyone else."""
    perms = {"list": f"{app_label}.view_{model}", "retrieve": f"{app_label}.view_{model}"}
    if not read_only:
        perms |= {"create": f"{app_label}.add_{model}", "update": f"{app_label}.change_{model}",
                  "partial_update": f"{app_label}.change_{model}", "destroy": f"{app_label}.change_{model}"}
    return perms
