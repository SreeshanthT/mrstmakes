from django.contrib.auth import get_user_model

from .models import AuditLog


def log(actor, action, table_name, row_id, before=None, after=None):
    """Write one audit row. Called from services, inside their transaction."""
    return AuditLog.objects.create(
        actor=actor if isinstance(actor, get_user_model()) and actor.pk else None,
        action=action,
        table_name=table_name,
        row_id=str(row_id),
        before_json=before or {},
        after_json=after or {},
    )
