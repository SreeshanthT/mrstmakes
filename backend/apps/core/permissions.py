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
