"""All sales rules. Views call these; webhooks and tasks can too."""
from django.db import transaction
from django.forms.models import model_to_dict

from apps.core import audit

from .models import Channel, Customer


def _snapshot(obj, fields):
    data = model_to_dict(obj, fields=fields)
    return {k: str(v) if v is not None and not isinstance(v, (bool, int, dict, list)) else v for k, v in data.items()}


def _create(actor, model, table, **data):
    obj = model.objects.create(**data)
    obj.refresh_from_db()  # log the values as saved (e.g. Decimal 0.00, not the raw default 0)
    fields = [f.name for f in model._meta.concrete_fields if f.editable and not f.primary_key]
    audit.log(actor, "create", table, obj.pk, after=_snapshot(obj, fields))
    return obj


def _update(actor, model, table, pk, **changes):
    obj = model.objects.select_for_update().get(pk=pk)
    before = _snapshot(obj, list(changes))
    for field, value in changes.items():
        setattr(obj, field, value)
    obj.save()
    audit.log(actor, "update", table, obj.pk, before=before, after=_snapshot(obj, list(changes)))
    return obj


@transaction.atomic
def create_channel(*, actor, **data) -> Channel:
    return _create(actor, Channel, "sales_channel", **data)


@transaction.atomic
def update_channel(*, actor, channel_id, **changes) -> Channel:
    return _update(actor, Channel, "sales_channel", channel_id, **changes)


@transaction.atomic
def create_customer(*, actor, **data) -> Customer:
    return _create(actor, Customer, "sales_customer", **data)


@transaction.atomic
def update_customer(*, actor, customer_id, **changes) -> Customer:
    return _update(actor, Customer, "sales_customer", customer_id, **changes)
