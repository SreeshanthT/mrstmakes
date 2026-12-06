import uuid

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TimeStamped


class Channel(TimeStamped):
    class Kind(models.TextChoices):
        MARKETPLACE = "marketplace"
        STORE = "store"
        WHATSAPP = "whatsapp"

    code = models.CharField(max_length=30, unique=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    # 0..100 on the model, so the API, the admin and any other caller share one rule
    commission_pct = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["marketplace", "store", "whatsapp"]), name="channel_kind_valid"
            )
        ]

    def __str__(self):
        return self.code


class ChannelListing(TimeStamped):
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="listings")
    channel = models.ForeignKey(Channel, on_delete=models.PROTECT, related_name="listings")
    external_id = models.CharField(max_length=80, blank=True)  # ASIN, FSN, store product id
    price = models.DecimalField(max_digits=12, decimal_places=2)
    qty_pushed = models.IntegerField(default=0)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "channel"], name="listing_unique_product_channel")
        ]


class Customer(TimeStamped):
    name = models.CharField(max_length=160)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address_json = models.JSONField(default=dict, blank=True)
    source_channel = models.ForeignKey(Channel, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # the store account whose orders these are (#337): one account has a row per ship-to it ordered to
    store_account = models.ForeignKey("store.StoreAccount", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="customers")
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class SalesOrder(TimeStamped):
    class Status(models.TextChoices):
        NEW = "new"
        CONFIRMED = "confirmed"
        IN_PRODUCTION = "in_production"
        READY = "ready"
        SHIPPED = "shipped"
        DELIVERED = "delivered"
        CANCELLED = "cancelled"
        RETURNED = "returned"

    class Payment(models.TextChoices):
        PENDING = "pending"
        PAID = "paid"
        REFUNDED = "refunded"
        COD = "cod"

    class Method(models.TextChoices):
        """How a paid order was paid: online, or recorded by staff after collecting it outside the app."""
        NONE = "", "Not recorded"
        RAZORPAY = "razorpay"
        UPI = "upi"
        BANK = "bank"
        CASH = "cash"
        OTHER = "other"

    class Mode(models.TextChoices):
        """How a website order is to be paid, fixed when it is placed (store_payment_mode at that moment)."""
        NONE = "", "Not a website order"
        OFFLINE = "offline"
        RAZORPAY = "razorpay"

    order_no = models.CharField(max_length=30, unique=True)
    channel = models.ForeignKey(Channel, on_delete=models.PROTECT, related_name="orders")
    channel_order_ref = models.CharField(max_length=120)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.NEW)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shipping_fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_status = models.CharField(max_length=10, choices=Payment.choices, default=Payment.PENDING)
    placed_at = models.DateTimeField()
    # online payment (the own store, Razorpay): the gateway's order id, its payment id, and when it was paid
    payment_ref = models.CharField(max_length=64, blank=True)
    payment_id = models.CharField(max_length=64, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    payment_method = models.CharField(max_length=10, choices=Method.choices, default="", blank=True)
    payment_mode = models.CharField(max_length=10, choices=Mode.choices, default="", blank=True)
    # the customer's link to the order status page; never the order number, which is guessable
    public_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        permissions = [("confirm_salesorder", "Can confirm sales orders"), ("cancel_salesorder", "Can cancel sales orders"),
                       ("ship_salesorder", "Can ship sales orders"),
                       ("record_payment_salesorder", "Can record a payment taken outside the app")]
        indexes = [models.Index(fields=["status", "placed_at"])]
        constraints = [
            models.UniqueConstraint(fields=["channel", "channel_order_ref"], name="order_unique_channel_ref"),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "new", "confirmed", "in_production", "ready",
                        "shipped", "delivered", "cancelled", "returned",
                    ]
                ),
                name="order_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(payment_status__in=["pending", "paid", "refunded", "cod"]),
                name="order_payment_valid",
            ),
            models.UniqueConstraint(fields=["payment_ref"], condition=~models.Q(payment_ref=""),
                                    name="order_payment_ref_unique"),
            # the same lists as Method and Mode (tested: test_record_payment)
            models.CheckConstraint(
                condition=models.Q(payment_method__in=["", "razorpay", "upi", "bank", "cash", "other"]),
                name="order_payment_method_valid",
            ),
            models.CheckConstraint(condition=models.Q(payment_mode__in=["", "offline", "razorpay"]),
                                   name="order_payment_mode_valid"),
        ]

    def __str__(self):
        return self.order_no


class OrderItem(TimeStamped):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="order_items")
    qty = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)  # snapshot
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)  # snapshot
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)  # set at ship time
    # an item bought from a web quote (the own store): its photo, model and sliced file
    store_quote = models.ForeignKey("store.LithophaneQuote", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="order_items")
    # an item bought from a honeycomb quote (P2.10): its photo, settings and print files
    honeycomb_quote = models.ForeignKey("honeycomb.HoneycombQuote", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="order_items")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(qty__gt=0), name="order_item_qty_positive"),
            models.CheckConstraint(condition=models.Q(store_quote__isnull=True) | models.Q(honeycomb_quote__isnull=True),
                                   name="order_item_one_quote"),
        ]
