from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, Permission, User
from django.utils import timezone

from apps.catalog.models import FilamentSpool, Printer, Product
from apps.sales.models import Channel, Customer, OrderItem, SalesOrder


ROLE_ALIASES = {"Production": "Production Manager"}  # short name used across the tests


def make_user(username="owner", role="Owner", perms=None):
    """A staff user in `role` (a default group from the roles migration, so it holds its default
    permissions). With perms=["app.codename", ...] the user gets a fresh group with only those."""
    user = User.objects.create_user(username, password="pw12345")
    if perms is not None:
        group = Group.objects.create(name=f"custom-{username}")
        for name in perms:
            app_label, codename = name.split(".", 1)
            group.permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    else:
        group, _ = Group.objects.get_or_create(name=ROLE_ALIASES.get(role, role))
    user.groups.add(group)
    return user


def make_product(sku="DSK-001", **kw):
    return Product.objects.create(sku=sku, name=kw.pop("name", "Desk dino"), category="decor", **kw)


def make_printer(code="A1-01", watts=100, **kw):
    return Printer.objects.create(code=code, name="Bambu A1", avg_watts=watts, **kw)


def make_spool(grams=1000, cost_per_kg="900.00"):
    return FilamentSpool.objects.create(
        material="PLA", colour="white", grams_initial=grams, grams_left=grams, cost_per_kg=Decimal(cost_per_kg)
    )


def make_order_item(product, qty=1, ref="ORD-1"):
    channel, _ = Channel.objects.get_or_create(code="whatsapp", defaults={"kind": "whatsapp"})
    customer = Customer.objects.create(name="Test Buyer")
    order = SalesOrder.objects.create(
        order_no=f"MST-{ref}", channel=channel, channel_order_ref=ref, customer=customer,
        placed_at=timezone.now(),
    )
    return OrderItem.objects.create(order=order, product=product, qty=qty, unit_price=Decimal("149.00"))


def finished_batch_lot(actor, product, printer, spool, qty=9, good=9):
    """Plan, start, finish (2 h, 90 g) and QC a batch; returns (batch, lot)."""
    from apps.production import services

    batch = services.plan_batch(actor=actor, printer=printer, product=product, qty_planned=qty)
    batch = services.start_batch(actor=actor, batch_id=batch.pk)
    services.finish_batch(
        actor=actor, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=2),
        spools=[{"spool": spool, "grams_used": Decimal("90")}],
    )
    return services.qc_batch(actor=actor, batch_id=batch.pk, qty_good=good, qty_rejected=qty - good, location="A2")
