"""Store tables (docs/05 "lithophane_quote"). Rules live in services.py."""
import uuid

from django.db import models
from django.db.models import Q

from apps.core.models import TimeStamped


class LithophaneQuote(TimeStamped):
    """One customer's quote: the photo, the instant estimate, then the exact price from the real slice.
    `token` is the only id a customer ever sees. Unpaid quotes are deleted with their files when they
    expire; an ordered quote's photo belongs to its lithophane unit (docs/05)."""

    class Status(models.TextChoices):
        AWAITING_UPLOAD = "awaiting_upload"
        SLICING = "slicing"
        READY = "ready"
        FAILED = "failed"
        EXPIRED = "expired"
        ORDERED = "ordered"

    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    size = models.ForeignKey("catalog.LithophaneSize", on_delete=models.PROTECT, related_name="quotes")
    # a ready-made design instead of the customer's photo (P2.6): the order's product
    design = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="design_quotes")
    params = models.JSONField(default=dict, blank=True)  # crop, brightness, contrast as the customer set them
    is_test = models.BooleanField(default=False)  # a staff test slice of a size: never served to customers
    photo_key = models.CharField(max_length=300, blank=True)
    preview_key = models.CharField(max_length=300, blank=True)
    stl_key = models.CharField(max_length=300, blank=True)
    sliced_3mf_key = models.CharField(max_length=300, blank=True)
    # the instant estimate, from what the browser measured
    est_volume_mm3 = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    est_detail_mm = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    est_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    est_minutes = models.PositiveIntegerField(null=True, blank=True)
    est_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # the exact figures, from the real slice
    final_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    final_minutes = models.PositiveIntegerField(null=True, blank=True)
    final_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING_UPLOAD)
    failure_reason = models.CharField(max_length=500, blank=True)  # for staff and logs only
    consent_at = models.DateTimeField(null=True, blank=True)  # the customer agreed to us using the photo
    price_accepted_at = models.DateTimeField(null=True, blank=True)
    slice_started_at = models.DateTimeField(null=True, blank=True)  # the slicer worker began (not just queued)
    # the slicer profile versions of the exact slice: {"machine": id, "process": id, "filament": id}
    slice_profiles = models.JSONField(default=dict, blank=True)
    # the price steps as they were when the price was set (#334): the order page shows the Owner what it was sold at
    price_steps = models.JSONField(default=dict, blank=True)
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["status", "expires_at"], name="quote_status_expiry")]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["awaiting_upload", "slicing", "ready", "failed", "expired", "ordered"]),
                name="quote_status_valid"),
            models.CheckConstraint(
                condition=Q(est_volume_mm3__gte=0) | Q(est_volume_mm3__isnull=True),
                name="quote_est_volume_not_negative"),
            models.CheckConstraint(
                condition=Q(est_detail_mm__gte=0) | Q(est_detail_mm__isnull=True),
                name="quote_est_detail_not_negative"),
            models.CheckConstraint(
                condition=Q(est_grams__gte=0) | Q(est_grams__isnull=True),
                name="quote_est_grams_not_negative"),
            models.CheckConstraint(
                condition=Q(est_price__gte=0) | Q(est_price__isnull=True),
                name="quote_est_price_not_negative"),
            models.CheckConstraint(
                condition=Q(final_grams__gte=0) | Q(final_grams__isnull=True),
                name="quote_final_grams_not_negative"),
            models.CheckConstraint(
                condition=Q(final_price__gte=0) | Q(final_price__isnull=True),
                name="quote_final_price_not_negative"),
            models.CheckConstraint(
                condition=~Q(status__in=["ready", "ordered"])
                | Q(final_price__isnull=False, final_grams__isnull=False, final_minutes__isnull=False),
                name="quote_ready_has_final_figures"),
            models.CheckConstraint(
                condition=~Q(status="ordered") | Q(price_accepted_at__isnull=False, consent_at__isnull=False),
                name="quote_ordered_was_accepted"),
            models.CheckConstraint(
                condition=~Q(status="failed") | ~Q(failure_reason=""),
                name="quote_failed_has_reason"),
        ]

    def __str__(self):
        return f"Quote {self.token} ({self.status})"


class StoreShowcase(TimeStamped):
    """A card in the store home page's "More from the workshop" row (docs/05 "store_showcase"; #300): custom
    printables, product lines coming soon, and so on. The Owner keeps them in the admin panel. Made inactive,
    never deleted."""

    class Badge(models.TextChoices):
        NONE = "none"
        NEW = "new"
        COMING_SOON = "coming_soon"

    title = models.CharField(max_length=80)
    text = models.CharField(max_length=300, blank=True)
    # storage keys: never returned, links only
    image_key = models.CharField(max_length=300, blank=True)
    image_pending_key = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=200, blank=True)  # a store path, e.g. /photo/honeycomb; empty = no link
    badge = models.CharField(max_length=12, choices=Badge.choices, default=Badge.NONE)
    sort = models.PositiveIntegerField(default=0)  # 1, 2, ... first; 0 = no position, after them
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(badge__in=["none", "new", "coming_soon"]),
                                   name="store_showcase_badge_valid"),
            # the same rule as the API: a path in this store only (no "//", "\\", spaces or other sites)
            models.CheckConstraint(condition=Q(link="") | (Q(link__regex=r"^/[A-Za-z0-9._~/?=&%#-]*$")
                                                           & ~Q(link__startswith="//")),
                                   name="store_showcase_link_is_a_store_path"),
        ]

    def __str__(self):
        return self.title


# ---- customer accounts (docs/05 "store_account"; #337) -------------------------------------------------------

class StoreAccount(TimeStamped):
    """A store customer who signs in, by an emailed code or a password. Never a staff user: it has no roles, no
    panel login, and the staff token is never read where its session is (apps/store/accounts.py)."""

    email = models.EmailField(max_length=254, unique=True)  # lower-case, verified by a code
    password = models.CharField(max_length=128, blank=True)  # a Django password hash; blank = none set
    name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    verified_at = models.DateTimeField()
    last_login_at = models.DateTimeField(null=True, blank=True)
    active = models.BooleanField(default=True)

    # what DRF asks of request.user
    is_authenticated = True
    is_anonymous = False

    def __str__(self):
        return self.email


class StoreAddress(TimeStamped):
    """A ship-to in an account's address book (at most 10, one default)."""

    account = models.ForeignKey(StoreAccount, on_delete=models.CASCADE, related_name="addresses")
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20)
    line1 = models.CharField(max_length=200)
    line2 = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=80)
    state = models.CharField(max_length=80)
    pincode = models.CharField(max_length=6)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_default", "id"]
        constraints = [models.UniqueConstraint(fields=["account"], condition=Q(is_default=True),
                                               name="store_address_one_default")]


class StoreLoginCode(models.Model):
    """A 6-digit sign-in code emailed to an address: 10 minutes, 5 tries, used once. Only its HMAC is kept."""

    email = models.EmailField(max_length=254, db_index=True)
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    tries = models.PositiveSmallIntegerField(default=0)
    used_at = models.DateTimeField(null=True, blank=True)


class StoreSession(models.Model):
    """A signed-in browser: the cookie holds the key, the table its SHA-256. `method` is how it signed in (a code
    session may set a new password without the old one: the forgotten-password path)."""

    class Method(models.TextChoices):
        CODE = "code"
        PASSWORD = "password"

    account = models.ForeignKey(StoreAccount, on_delete=models.CASCADE, related_name="sessions")
    key_hash = models.CharField(max_length=64, unique=True)
    method = models.CharField(max_length=10, choices=Method.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(method__in=["code", "password"]),
                                              name="store_session_method_valid")]


# ---- cart and wishlist (docs/05 "store_cart_line"; #339) ------------------------------------------------------

class StoreCartLine(TimeStamped):
    """A line in an account's cart: a listed stocked product × qty, or a priced quote (a lithophane or honeycomb,
    a ready-made design's too) by its token. Re-priced and re-checked on every read (apps/store/cart.py)."""

    account = models.ForeignKey(StoreAccount, on_delete=models.CASCADE, related_name="cart_lines")
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    quote_token = models.UUIDField(null=True, blank=True)
    qty = models.PositiveIntegerField(default=1)
    seen_price = models.DecimalField(max_digits=12, decimal_places=2)  # the unit price when added: "price changed"

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=Q(product__isnull=False, quote_token__isnull=True)
                                   | Q(product__isnull=True, quote_token__isnull=False, qty=1),
                                   name="store_cart_line_one_kind"),
            models.CheckConstraint(condition=Q(qty__gte=1), name="store_cart_line_qty_positive"),
            models.UniqueConstraint(fields=["account", "product"], name="store_cart_one_line_per_product"),
            models.UniqueConstraint(fields=["account", "quote_token"], name="store_cart_one_line_per_quote"),
        ]


class StoreWishlistItem(TimeStamped):
    """Something a customer keeps for later: a shop product, a lithophane design (both products) or a honeycomb
    design."""

    account = models.ForeignKey(StoreAccount, on_delete=models.CASCADE, related_name="wishlist")
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    honeycomb_design = models.ForeignKey("honeycomb.HoneycombDesign", null=True, blank=True,
                                         on_delete=models.CASCADE, related_name="+")

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(condition=Q(product__isnull=False, honeycomb_design__isnull=True)
                                   | Q(product__isnull=True, honeycomb_design__isnull=False),
                                   name="store_wishlist_one_kind"),
            models.UniqueConstraint(fields=["account", "product"], name="store_wishlist_one_per_product"),
            models.UniqueConstraint(fields=["account", "honeycomb_design"], name="store_wishlist_one_per_design"),
        ]
