from django.contrib.auth.models import Group, User
from rest_framework import serializers

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor = serializers.CharField(source="actor.username", default=None, read_only=True)  # empty for system jobs
    table = serializers.CharField(source="table_name", read_only=True)
    row = serializers.CharField(source="row_id", read_only=True)
    before = serializers.JSONField(source="before_json", read_only=True)
    after = serializers.JSONField(source="after_json", read_only=True)

    class Meta:
        model = AuditLog
        fields = ["id", "occurred_at", "actor", "action", "table", "row", "before", "after"]
        read_only_fields = fields


class UserSerializer(serializers.ModelSerializer):
    """A staff login as the panel shows it. Never the password."""

    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "email", "role", "is_active", "is_superuser",
                  "last_login", "date_joined"]
        read_only_fields = fields

    def get_role(self, user):
        if user.is_superuser:
            return "Owner"
        names = sorted(g.name for g in user.groups.all())  # prefetched
        return names[0] if names else None


class UserCreateSerializer(serializers.Serializer):
    username = serializers.RegexField(r"^[\w.@+-]+$", max_length=150,
                                      error_messages={"invalid": "Letters, digits and @ . + - _ only."})
    password = serializers.CharField(max_length=128, trim_whitespace=False)
    role = serializers.CharField(max_length=150)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    email = serializers.EmailField(required=False, allow_blank=True, default="")


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.CharField(max_length=150, required=False)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)


class PasswordSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class RoleSerializer(serializers.ModelSerializer):
    users = serializers.IntegerField(read_only=True)
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = Group
        fields = ["id", "name", "users", "permissions"]

    def get_permissions(self, group):
        return sorted(f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.all())
