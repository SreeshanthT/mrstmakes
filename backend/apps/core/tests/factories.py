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


def put_on_sale(*names):
    """Sell these photo products in the store (#385), every one of them without names: only line art is by default."""
    from apps.core.models import Setting
    from apps.core.services import PHOTO_PRODUCTS

    for name in names or PHOTO_PRODUCTS:
        Setting.objects.update_or_create(key=f"store_{name}_status", defaults={"value": "on_sale"})


def default_photo_products():
    """Back to the default statuses: only line art on sale. For fixtures that build on one which sells everything, so
    what must work for a researching product is tested on one."""
    from apps.core.models import Setting
    from apps.core.services import PHOTO_PRODUCTS

    Setting.objects.filter(key__in=[f"store_{name}_status" for name in PHOTO_PRODUCTS]).delete()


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


def print_run(actor, batch, printer, spool, *, hours=2, grams="90", qty=None, lines=None, outcome="finished"):
    """Assign the printer to the batch (if it is not yet) and print one finished run on it: `hours` long,
    `grams` from the spool. Runs on one printer follow each other, the first starting 12 h ago."""
    from apps.production import services
    from apps.production.models import PrinterAssignment, PrintRun

    if not PrinterAssignment.objects.filter(printer=printer, batch=batch).exists():
        services.assign_printer(actor=actor, printer_id=printer.pk, batch_id=batch.pk)
    last_end = (PrintRun.objects.filter(printer=printer, ended_at__isnull=False).order_by("-ended_at")
                .values_list("ended_at", flat=True).first())
    started = last_end or timezone.now() - timedelta(hours=12)
    run = services.start_run(actor=actor, batch_id=batch.pk, printer_id=printer.pk, started_at=started)
    spools = [{"spool": spool, "grams_used": Decimal(grams)}] if spool is not None else []
    return services.finish_run(actor=actor, run_id=run.pk, ended_at=started + timedelta(hours=hours), outcome=outcome,
                               spools=spools, qty=qty, lines=lines)


def finished_batch_lot(actor, product, printer, spool, qty=9, good=9):
    """Plan a batch, print one run (2 h, 90 g, `qty` pieces), QC it and close it; returns (batch, lot)."""
    from apps.production import services

    batch = services.plan_batch(actor=actor, product=product, qty_planned=qty)
    run = print_run(actor, batch, printer, spool, qty=qty)
    line = run.lines.get()
    services.qc_run(actor=actor, run_id=run.pk, lines=[{"line": line.pk, "qty_good": good, "qty_rejected": qty - good}])
    batch, lot, _ = services.close_batch(actor=actor, batch_id=batch.pk, location="A2")
    return batch, lot


def batches_by_hand():
    """Made-to-order units wait for staff to plan their batches (the `manual` batch mode): for tests of the
    planning steps themselves. The default (`auto`) puts them on a plate at confirm, build or approval (#373)."""
    from apps.core.models import Setting

    Setting.objects.update_or_create(key="production_batch_mode", defaults={"value": "manual"})
