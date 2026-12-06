"""One-off import of the old honeycomb app (`honeycomb_app`, app `studio`) into this platform (#252).

Reads the old DATA_DIR read-only: `db.sqlite3` with the stdlib sqlite3 module (no old models needed) and the files
under `private/`. Frames are matched or created inactive; each old order becomes a WhatsApp-channel order with one
item and one honeycomb unit holding copies of its files. Running it again skips what is already imported
(`HoneycombUnit.legacy_number` is unique). docs/honeycomb.md "Import from the old app".
"""
import datetime
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.core import audit
from apps.core.exceptions import DomainError

log = logging.getLogger(__name__)

VIA = "import_honeycomb"
SKU = "HONEYCOMB"

#: old status -> (order status, payment status, unit status or None for "built when it has a zip")
STATUS_MAP = {
    "new": ("new", "pending", None),
    "confirmed": ("confirmed", "pending", None),
    "paid": ("confirmed", "paid", None),
    "printing": ("in_production", "paid", "printing"),
    "shipped": ("shipped", "paid", "done"),
    "done": ("delivered", "paid", "done"),
    "cancelled": ("cancelled", "pending", "cancelled"),
}

CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
                 ".zip": "application/zip", ".heic": "image/heic"}


@dataclass
class Summary:
    dry_run: bool = False
    frames_matched: list = field(default_factory=list)
    frames_created: list = field(default_factory=list)
    frames_refused: list = field(default_factory=list)  # (label, reason): its orders come in without a frame
    imported: list = field(default_factory=list)
    already: list = field(default_factory=list)
    failed: list = field(default_factory=list)  # (old number, reason)
    to_check: list = field(default_factory=list)  # (old number, price, why)
    missing_files: list = field(default_factory=list)  # (old number, what, path)
    notes: list = field(default_factory=list)  # (old number, {"notes", "admin_notes"}): no field here to hold them

    def lines(self) -> list[str]:
        head = "Dry run: nothing was written." if self.dry_run else "Import done."
        out = [head,
               f"Frames matched: {len(self.frames_matched)} {', '.join(self.frames_matched)}".rstrip(),
               f"Frames created (inactive): {len(self.frames_created)} {', '.join(self.frames_created)}".rstrip(),
               *(f"Frame not created: {label}: {reason}" for label, reason in self.frames_refused),
               f"Orders imported: {len(self.imported)}",
               f"Orders already imported: {len(self.already)}",
               f"Orders failed: {len(self.failed)}"]
        out += [f"  {number}: {reason}" for number, reason in self.failed]
        if self.to_check:
            out.append(f"Prices to check: {len(self.to_check)}")
            out += [f"  {number}: Rs {price} ({why})" for number, price, why in self.to_check]
        if self.notes:
            out.append(f"Orders with notes (kept in the audit log): {len(self.notes)}")
            out += [f"  {number}: " + " | ".join(f"{k}: {v}" for k, v in n.items()) for number, n in self.notes]
        if self.missing_files:
            out.append(f"Files missing: {len(self.missing_files)}")
            out += [f"  {number}: {what} ({path})" for number, what, path in self.missing_files]
        return out


class OldData:
    """The old app's database (read-only) and its private files."""

    def __init__(self, data_dir):
        self.root = Path(data_dir)
        db = self.root / "db.sqlite3"
        if not db.is_file():
            raise DomainError("old_db_missing", f"No db.sqlite3 in {self.root}")
        self.conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row

    def close(self):
        self.conn.close()

    def frames(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM studio_framesize ORDER BY sort_order, id").fetchall()

    def orders(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT o.*, u.original AS u_original, u.prepared AS u_prepared, u.consent AS u_consent "
            "FROM studio_order o LEFT JOIN studio_upload u ON u.id = o.upload_id ORDER BY o.created, o.id"
        ).fetchall()

    def file(self, rel: str | None) -> Path | None:
        """The file at a stored relative path, never outside private/; None when blank or missing."""
        if not rel:
            return None
        base = (self.root / "private").resolve()
        path = (base / rel).resolve()
        if base not in path.parents or not path.is_file():
            return None
        return path


def _json(text) -> dict:
    if not text:
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _when(text):
    """The old app ran with USE_TZ = True, so its sqlite holds naive UTC times."""
    parsed = parse_datetime(str(text)) if text else None
    if parsed is not None and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, datetime.timezone.utc)
    return parsed


def _product():
    from apps.catalog.models import Product

    product = (Product.objects.filter(sku=SKU, active=True, deleted_at__isnull=True).first()
               or Product.objects.filter(category="honeycomb", tracking_level="unit", active=True,
                                         deleted_at__isnull=True).order_by("id").first())
    if product is None:
        raise DomainError("honeycomb_product_missing", "There is no honeycomb product to import the orders as")
    return product


# ---- frames ------------------------------------------------------------------------------------------------------

def _match_frames(old: OldData, summary: Summary, *, dry_run: bool) -> dict:
    """{old frame id: FrameSize (or None in a dry run for one that would be created)}."""
    from django.db.models.functions import Lower

    from . import services
    from .models import FrameSize

    product = _product()
    found = {}
    for row in old.frames():
        dims = (Decimal(str(row["art_width"])).quantize(Decimal("0.1")),
                Decimal(str(row["art_height"])).quantize(Decimal("0.1")),
                Decimal(str(row["frame_width"])).quantize(Decimal("0.1")))
        # the same frame, under its own name or the "(old)" name an earlier run gave it
        names = [row["name"].lower(), f"{row['name']} (old)"[:60].lower()]
        match = (FrameSize.objects.annotate(lname=Lower("name"))
                 .filter(lname__in=names, shape=row["shape"], style="honeycomb", art_width_mm=dims[0], art_height_mm=dims[1],
                         frame_width_mm=dims[2]).order_by("id").first())
        label = f"{row['name']} ({row['shape']})"
        if match:
            found[row["id"]] = match
            summary.frames_matched.append(label)
            continue
        name = row["name"]
        # the old app's frames are the all-black honeycomb's (#327)
        if FrameSize.objects.annotate(lname=Lower("name")).filter(lname=name.lower(), shape=row["shape"],
                                                                  style="honeycomb").exists():
            name = f"{name} (old)"[:60]
        try:
            with transaction.atomic():  # savepoint: the checks run (and refuse) the same in a dry run
                found[row["id"]] = services.create_size(
                    actor=None, name=name, shape=row["shape"], art_width_mm=dims[0], art_height_mm=dims[1],
                    frame_width_mm=dims[2], allow_portrait=bool(row["allow_portrait"]),
                    allow_landscape=bool(row["allow_landscape"]), product=product, active=False,
                    sort_order=row["sort_order"] or 0)
                if dry_run:
                    transaction.set_rollback(True)
        except DomainError as exc:
            found[row["id"]] = None
            reasons = "; ".join(f"{k}: {' '.join(map(str, v))}" for k, v in exc.fields.items()) or exc.message
            summary.frames_refused.append((label, reasons))
            continue
        summary.frames_created.append(f"{name} ({row['shape']})")
    return found


# ---- orders ------------------------------------------------------------------------------------------------------

def _customer(row, channel):
    from apps.sales import services as sales
    from apps.sales.models import Customer

    name = (row["name"] or "").strip()[:160] or "Imported customer"
    phone = (row["phone"] or "").strip()[:30]
    email = (row["email"] or "").strip()
    text = (row["address"] or "").strip()
    address = {"line1": text} if text else {}
    # reused only with exactly these details (as the store does): an order never takes another order's address
    for customer in Customer.objects.filter(phone=phone, active=True).order_by("id") if phone else ():
        if (customer.name == name and customer.email.lower() == email.lower()
                and customer.address_json == address):
            return customer
    return sales.create_customer(actor=None, name=name, phone=phone, email=email, address_json=address,
                                 source_channel=channel)


def _files(old: OldData, row, cancelled: bool) -> tuple[dict, list]:
    """{unit field: (published name, path, content type)} for what exists; and [(what, stored path)] missing."""
    wanted = [("photo_key", "photo", row["u_original"]), ("prepared_key", "prepared", row["u_prepared"]),
              ("client_preview_key", "client-preview", row["client_preview"]),
              ("final_preview_key", "final-preview", row["final_preview"]),
              ("stl_zip_key", None, row["stl_package"])]
    found, missing = {}, []
    if cancelled:
        return found, missing  # a cancelled order's photo would be purged at once: never copy it
    for key_field, stem, rel in wanted:
        if not rel:
            continue
        path = old.file(rel)
        if path is None:
            missing.append((key_field.removesuffix("_key"), rel))
            continue
        suffix = path.suffix.lower()
        name = f"{row['number']}{suffix}" if stem is None else f"{stem}{suffix}"
        found[key_field] = (name, path, CONTENT_TYPES.get(suffix, "application/octet-stream"))
    return found, missing


def _import_order(old: OldData, row, frames: dict, summary: Summary, *, channel, gst_pct, product) -> None:
    from apps.core import storage
    from apps.sales import services as sales
    from apps.store.services import gst_split

    from . import services
    from .models import HoneycombUnit

    number = row["number"]
    status = STATUS_MAP.get(row["status"])
    if status is None:
        raise DomainError("unknown_status", f"Unknown old status {row['status']!r}")
    order_status, payment_status, unit_status = status
    frame = frames.get(row["frame_id"]) if row["frame_id"] is not None else None
    old_price = None
    if row["frame_id"] is not None:
        price_row = old.conn.execute("SELECT price FROM studio_framesize WHERE id = ?", (row["frame_id"],)).fetchone()
        old_price = price_row["price"] if price_row else None
    gross = Decimal(old_price or 0)
    summary.to_check.append((number, gross, "old frame price" if old_price else "the frame had no price"))
    files, missing = _files(old, row, cancelled=order_status == "cancelled")
    summary.missing_files += [(number, what, rel) for what, rel in missing]
    item_product = frame.product if frame is not None else product
    notes = {k: (row[k] or "").strip() for k in ("notes", "admin_notes") if (row[k] or "").strip()}
    if notes:
        summary.notes.append((number, notes))
    if summary.dry_run:
        # what create_order would refuse, without writing anything
        from apps.sales.models import SalesOrder

        if not item_product.active or item_product.deleted_at is not None:
            raise DomainError("product_inactive", f"Product {item_product.sku} is not active")
        if SalesOrder.objects.filter(channel=channel, channel_order_ref=number).exists():
            raise DomainError("duplicate_order", f"Order {number} from {channel.code} is already recorded")
        summary.imported.append(number)
        return

    net, _gst = gst_split(gross, gst_pct)
    placed = _when(row["created"]) or timezone.now()
    written = []
    try:
        with transaction.atomic():
            customer = _customer(row, channel)
            order = sales.create_order(
                actor=None, channel=channel, customer=customer, channel_order_ref=number, placed_at=placed,
                items=[{"product": item_product, "qty": 1, "unit_price": net, "gst_rate": gst_pct}])
            item = order.items.get()
            if payment_status == "paid":  # the old app kept no payment time: the order time stands in
                sales._mark_paid(None, order, method="other", payment_id=f"import:{number}"[:64], paid_at=placed)
            order.status = order_status
            order.save(update_fields=["status", "updated_at"])
            audit.log(None, "update", "sales_salesorder", order.pk, {"status": "new"},
                      {"status": order_status, "via": VIA, "legacy_number": number, **notes})

            unit = None
            for _attempt in range(5):
                try:
                    with transaction.atomic():
                        unit = HoneycombUnit.objects.create(
                            order_item=item, unit_code=services.next_unit_code(), legacy_number=number,
                            frame_spec=_json(row["frame_spec"]), settings=_json(row["settings"]),
                            build_stats={k: v for k, v in _json(row["build_stats"]).items() if k != "settings"},
                            consent_at=placed if row["u_consent"] else None)
                    break
                except IntegrityError:
                    if HoneycombUnit.objects.filter(legacy_number=number).exists():
                        raise
                    continue
            if unit is None:
                raise DomainError("unit_code_unavailable", "Could not issue a honeycomb unit code")
            storage.delete_folder(f"honeycomb/{unit.unit_code}")  # never mix in leftovers of a rolled-back attempt
            for key_field, (name, path, content_type) in files.items():
                key = storage.put_bytes(f"honeycomb/{unit.unit_code}/{name}", path.read_bytes(), content_type)
                written.append(key)
                setattr(unit, key_field, key)
            unit.status = unit_status or ("built" if unit.stl_zip_key else "awaiting_build")
            if order_status == "cancelled":
                unit.photo_deleted_at = timezone.now()
            unit.save()
            audit.log(None, "create", "honeycomb_honeycombunit", unit.pk, None,
                      {"unit_code": unit.unit_code, "legacy_number": number, "status": unit.status, "via": VIA})
            if order_status == "confirmed":
                sales.refresh_order_status(order, None)  # paid with its unit: in production, as a native order
    except Exception:
        for key in written:
            try:
                storage.delete(key)
            except Exception:  # noqa: BLE001 - the unit folder is purged with the photo later anyway
                log.warning("could not delete %s after a failed import", key, exc_info=True)
        raise
    summary.imported.append(number)


def run(data_dir, *, dry_run: bool = False) -> Summary:
    """Import the old app at `data_dir`. Each order has its own transaction; one that fails is listed and the rest go
    on. A dry run reads and checks everything and writes nothing."""
    from apps.core.services import get_decimal
    from apps.sales.models import Channel

    from .models import HoneycombUnit

    summary = Summary(dry_run=dry_run)
    old = OldData(data_dir)
    try:
        channel = Channel.objects.filter(code="whatsapp").first()
        if channel is None or not channel.active:
            raise DomainError("channel_missing", "The WhatsApp channel is missing or inactive")
        product = _product()
        gst_pct = get_decimal("store_gst_pct")
        if dry_run:
            with transaction.atomic():
                frames = _match_frames(old, summary, dry_run=True)
                transaction.set_rollback(True)
        else:
            with transaction.atomic():
                frames = _match_frames(old, summary, dry_run=False)
        done = set(HoneycombUnit.objects.exclude(legacy_number=None).values_list("legacy_number", flat=True))
        for row in old.orders():
            number = row["number"]
            if number in done:
                summary.already.append(number)
                continue
            try:
                _import_order(old, row, frames, summary, channel=channel, gst_pct=gst_pct, product=product)
            except Exception as exc:  # noqa: BLE001 - listed in the summary; the other orders go on
                summary.failed.append((number, f"{type(exc).__name__}: {exc}"[:300]))
    finally:
        old.close()
    return summary
