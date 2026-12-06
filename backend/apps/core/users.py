"""Staff logins managed from the admin panel (docs/03 "Managing users").

Rules:
- one role (group) per user; setting it replaces the user's groups;
- superuser status is never given or removed here, and only a superuser may change a superuser;
- nobody changes their own role or deactivates themselves; the last active superuser stays active;
- passwords pass Django's validators and are never returned or audited;
- deactivating signs the user out at once (their API tokens are deleted).
"""
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework.authtoken.models import Token

from . import audit
from .exceptions import DomainError
from .roles import role_of

PROFILE_FIELDS = ("first_name", "last_name", "email")


def snapshot(user) -> dict:
    """What the audit log keeps about a user: never the password."""
    return {"username": user.username, **{f: getattr(user, f) for f in PROFILE_FIELDS},
            "role": role_of(user), "groups": sorted(user.groups.values_list("name", flat=True)),
            "is_active": user.is_active}


def _group(role: str) -> Group:
    try:
        return Group.objects.get(name=role)
    except Group.DoesNotExist:
        raise DomainError("validation_error", "Unknown role", {"role": [f"There is no role called {role!r}."]},
                          status_code=400) from None


def _check_password(password: str, user=None):
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise DomainError("validation_error", "The password is not strong enough",
                          {"password": list(exc.messages)}, status_code=400) from None


def _lock(user_id) -> User:
    try:
        return User.objects.select_for_update().get(pk=user_id)
    except (User.DoesNotExist, ValueError, TypeError):
        raise DomainError("not_found", "No such user", status_code=404) from None


def _guard(actor, user):
    if user.is_superuser and not actor.is_superuser:
        raise DomainError("superuser_protected", "Only a superuser can change a superuser", status_code=403)


@transaction.atomic
def create_user(*, actor, username: str, password: str, role: str, first_name="", last_name="", email="") -> User:
    username = username.strip()
    taken = DomainError("validation_error", "This username is taken",
                        {"username": ["A user with this username already exists."]}, status_code=400)
    if User.objects.filter(username__iexact=username).exists():
        raise taken
    group = _group(role)
    user = User(username=username, first_name=first_name, last_name=last_name, email=email, is_staff=False)
    _check_password(password, user)
    user.set_password(password)
    try:
        with transaction.atomic():  # the same name added at the same moment: a 400, not a 500
            user.save()
    except IntegrityError:
        raise taken from None
    user.groups.set([group])
    audit.log(actor, "create", "auth_user", user.pk, {}, {**snapshot(user), "via": "panel"})
    return user


@transaction.atomic
def update_user(*, actor, user_id, **changes) -> User:
    user = _lock(user_id)
    _guard(actor, user)
    before = snapshot(user)
    role = changes.pop("role", None)
    # compare with every group: "one role per user" also strips extra groups given in Django admin
    if role is not None and before["groups"] != [role]:
        if user.pk == actor.pk:
            raise DomainError("self_change", "You cannot change your own role", status_code=409)
        if user.is_superuser:
            raise DomainError("superuser_role", "A superuser has every permission; change superusers in Django admin",
                              status_code=409)
        user.groups.set([_group(role)])
    for field in PROFILE_FIELDS:
        if field in changes:
            setattr(user, field, changes[field])
    user.save(update_fields=list(PROFILE_FIELDS))
    after = snapshot(user)
    diff = [k for k in after if after[k] != before[k]]
    if diff:
        audit.log(actor, "update", "auth_user", user.pk, {k: before[k] for k in diff},
                  {**{k: after[k] for k in diff}, "via": "panel"})
    return user


@transaction.atomic
def set_password(*, actor, user_id, password: str) -> User:
    user = _lock(user_id)
    _guard(actor, user)
    _check_password(password, user)
    user.set_password(password)
    user.save(update_fields=["password"])
    if user.pk != actor.pk:
        Token.objects.filter(user=user).delete()  # an Owner reset signs the person out everywhere
    audit.log(actor, "update", "auth_user", user.pk, {}, {"password_changed": True, "via": "panel"})
    return user


@transaction.atomic
def set_active(*, actor, user_id, active: bool) -> User:
    user = _lock(user_id)
    _guard(actor, user)
    if user.is_active == active:
        return user
    if not active:
        if user.pk == actor.pk:
            raise DomainError("self_change", "You cannot deactivate yourself", status_code=409)
        if user.is_superuser:
            others = User.objects.select_for_update().filter(is_superuser=True, is_active=True).exclude(pk=user.pk)
            if not others.exists():
                raise DomainError("last_superuser", "The last active superuser cannot be deactivated",
                                  status_code=409)
    user.is_active = active
    user.save(update_fields=["is_active"])
    if not active:
        Token.objects.filter(user=user).delete()
    audit.log(actor, "update", "auth_user", user.pk, {"is_active": not active}, {"is_active": active, "via": "panel"})
    return user
