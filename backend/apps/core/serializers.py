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
