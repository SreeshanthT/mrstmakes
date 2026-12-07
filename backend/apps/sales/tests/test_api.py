from datetime import datetime, timedelta
from decimal import Decimal

from django.utils import timezone

from rest_framework.test import APITestCase

from apps.core.models import AuditLog
from apps.core.tests.factories import make_product, make_user
from apps.sales.models import Channel, Customer, SalesOrder
from apps.store.models import StoreAccount


class ApiTestCase(APITestCase):
    def setUp(self):
        self.users = {role: make_user(role.lower(), role) for role in ("Owner", "Production", "Packing", "Support")}

    def login(self, role):
        self.client.force_authenticate(self.users[role])


class SeedChannelsTests(APITestCase):
    def test_migrations_create_the_channels(self):
        kinds = dict(Channel.objects.values_list("code", "kind"))
        self.assertEqual(kinds, {"amazon": "marketplace", "flipkart": "marketplace", "whatsapp": "whatsapp",
                                 "website": "store"})
        # the marketplaces start at 0 % (set in Channels); the website starts at Razorpay's fee
        self.assertEqual(list(Channel.objects.exclude(commission_pct=0).values_list("code", flat=True)), ["website"])


class ChannelApiTests(ApiTestCase):
    def test_owner_creates_and_edits_channel(self):
        self.login("Owner")
        res = self.client.post("/api/v1/channels/", {"code": "store", "kind": "store"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        res = self.client.patch(f"/api/v1/channels/{res.data['id']}/", {"commission_pct": "12.50"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["commission_pct"], "12.50")
        log = AuditLog.objects.filter(table_name="sales_channel", action="update").get()
        self.assertEqual(log.before_json, {"commission_pct": "0.00"})
        self.assertEqual(log.after_json, {"commission_pct": "12.50"})
        self.assertEqual(log.actor, self.users["Owner"])

    def test_create_audit_records_saved_defaults(self):
        self.login("Owner")
        self.client.post("/api/v1/channels/", {"code": "store", "kind": "store"}, format="json")
        after = AuditLog.objects.get(table_name="sales_channel", action="create").after_json
        self.assertEqual(after["commission_pct"], "0.00")
        self.assertIs(after["active"], True)

    def test_commission_must_be_0_to_100(self):
        self.login("Owner")
        amazon = Channel.objects.get(code="amazon")
        for bad in ("-1", "100.01", "150"):
            res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"commission_pct": bad}, format="json")
            self.assertEqual(res.status_code, 400, bad)
            self.assertEqual(res.data["error"]["code"], "validation_error")
            self.assertIn("commission_pct", res.data["error"]["fields"])
        res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"commission_pct": "100"}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_code_and_kind_fixed_after_create(self):
        self.login("Owner")
        amazon = Channel.objects.get(code="amazon")
        res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"code": "amzn", "kind": "store"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(set(res.data["error"]["fields"]), {"code", "kind"})
        amazon.refresh_from_db()
        self.assertEqual((amazon.code, amazon.kind), ("amazon", "marketplace"))
        # sending the same values is harmless
        res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"code": "amazon", "active": False}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_other_roles_refused(self):
        amazon = Channel.objects.get(code="amazon")
        for role in ("Production", "Packing", "Support"):
            self.login(role)
            # Support lists channels for the order form (docs/03), but may not change them
            self.assertEqual(self.client.get("/api/v1/channels/").status_code, 200 if role == "Support" else 403, role)
            self.assertEqual(
                self.client.post("/api/v1/channels/", {"code": "x", "kind": "store"}, format="json").status_code,
                403, role,
            )
            res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"active": False}, format="json")
            self.assertEqual(res.status_code, 403, role)
            self.assertEqual(res.data["error"]["code"], "permission_denied")

    def test_delete_not_allowed(self):
        self.login("Owner")
        amazon = Channel.objects.get(code="amazon")
        self.assertEqual(self.client.delete(f"/api/v1/channels/{amazon.pk}/").status_code, 405)

    def test_anonymous_refused(self):
        self.assertEqual(self.client.get("/api/v1/channels/").status_code, 401)


class CustomerApiTests(ApiTestCase):
    def test_owner_and_support_manage_customers(self):
        for i, role in enumerate(("Owner", "Support")):
            self.login(role)
            res = self.client.post(
                "/api/v1/customers/",
                {"name": f"Anu {i}", "phone": f"+91 9000000{i}", "email": f"anu{i}@example.com"},
                format="json",
            )
            self.assertEqual(res.status_code, 201, res.data)
            cid = res.data["id"]
            self.assertEqual(self.client.get(f"/api/v1/customers/{cid}/").status_code, 200)
            res = self.client.patch(f"/api/v1/customers/{cid}/", {"active": False}, format="json")
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.data["active"])
            self.assertEqual(self.client.get("/api/v1/customers/").data["count"], i + 1)
        self.assertEqual(AuditLog.objects.filter(table_name="sales_customer", action="create").count(), 2)
        self.assertEqual(AuditLog.objects.filter(table_name="sales_customer", action="update").count(), 2)

    def test_search_on_name_phone_email(self):
        Customer.objects.create(name="Anu Thomas", phone="+919446000111", email="anu@example.com")
        Customer.objects.create(name="Biju K", phone="+919847000222", email="biju@mail.in")
        self.login("Support")
        for term, expected in (("thomas", "Anu Thomas"), ("9847", "Biju K"), ("mail.in", "Biju K")):
            res = self.client.get("/api/v1/customers/", {"search": term})
            self.assertEqual([c["name"] for c in res.data["results"]], [expected], term)

    def test_list_counts_orders_and_filters_accounts_and_active(self):
        channel, _ = Channel.objects.get_or_create(code="whatsapp", defaults={"kind": "whatsapp"})
        anu = Customer.objects.create(name="Anu")
        biju = Customer.objects.create(name="Biju", active=False,
                                       store_account=StoreAccount.objects.create(email="biju@example.com", verified_at=timezone.now()))
        now = timezone.now()
        for n, when in enumerate((now - timedelta(days=3), now)):
            SalesOrder.objects.create(order_no=f"MST-2000{n}", channel=channel, channel_order_ref=f"W{n}",
                                      customer=anu, placed_at=when)
        self.login("Support")
        self.client.get("/api/v1/customers/")
        with self.assertNumQueries(2):  # the count and the page, whatever the number of customers
            rows = {c["name"]: c for c in self.client.get("/api/v1/customers/").data["results"]}
        self.assertEqual((rows["Anu"]["orders_count"], rows["Biju"]["orders_count"]), (2, 0))
        self.assertLess(abs((datetime.fromisoformat(rows["Anu"]["last_order_at"]) - now).total_seconds()), 1)
        self.assertIsNone(rows["Biju"]["last_order_at"])
        for query, names in (({"has_account": "true"}, ["Biju"]), ({"has_account": "false"}, ["Anu"]),
                             ({"active": "false"}, ["Biju"]), ({"active": "true"}, ["Anu"])):
            res = self.client.get("/api/v1/customers/", query)
            self.assertEqual([c["name"] for c in res.data["results"]], names, query)
        detail = self.client.get(f"/api/v1/customers/{anu.pk}/").data
        self.assertEqual(detail["orders_count"], 2)
        orders = self.client.get("/api/v1/orders/", {"customer": anu.pk}).data["results"]
        self.assertEqual(sorted(o["order_no"] for o in orders), ["MST-20000", "MST-20001"])
        self.assertEqual(self.client.get("/api/v1/orders/", {"customer": biju.pk}).data["results"], [])
        self.assertEqual(self.client.get("/api/v1/orders/", {"customer": "x"}).data["results"], [])

    def test_a_customer_with_orders_keeps_its_details(self):
        channel, _ = Channel.objects.get_or_create(code="whatsapp", defaults={"kind": "whatsapp"})
        anu = Customer.objects.create(name="Anu", phone="9800000000", address_json={"city": "Kochi"})
        SalesOrder.objects.create(order_no="MST-20000", channel=channel, channel_order_ref="W0", customer=anu,
                                  placed_at=timezone.now())
        self.login("Support")
        url = f"/api/v1/customers/{anu.pk}/"
        res = self.client.patch(url, {"phone": "9811111111", "address_json": {"city": "Thrissur"}}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "customer_has_orders"))
        self.assertEqual(set(res.data["error"]["fields"]), {"phone", "address_json"})
        anu.refresh_from_db()
        self.assertEqual((anu.phone, anu.address_json), ("9800000000", {"city": "Kochi"}))
        # the same details sent back, and active, still save; the answer counts the orders (not annotated)
        res = self.client.patch(url, {"name": "Anu", "phone": "9800000000", "active": False}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["active"], res.data["orders_count"]), (False, 1))
        self.assertIsNotNone(res.data["last_order_at"])
        made = self.client.post("/api/v1/customers/", {"name": "New"}, format="json").data
        self.assertEqual((made["orders_count"], made["last_order_at"]), (0, None))
        self.assertEqual(self.client.patch(f"/api/v1/customers/{made['id']}/", {"phone": "1"}, format="json").status_code, 200)

    def test_production_and_packing_refused(self):
        customer = Customer.objects.create(name="Anu")
        for role in ("Production", "Packing"):
            self.login(role)
            self.assertEqual(self.client.get("/api/v1/customers/").status_code, 403, role)
            self.assertEqual(self.client.post("/api/v1/customers/", {"name": "x"}, format="json").status_code, 403)
            self.assertEqual(
                self.client.patch(f"/api/v1/customers/{customer.pk}/", {"name": "y"}, format="json").status_code, 403
            )

    def test_delete_not_allowed(self):
        customer = Customer.objects.create(name="Anu")
        self.login("Owner")
        self.assertEqual(self.client.delete(f"/api/v1/customers/{customer.pk}/").status_code, 405)
        self.assertTrue(Customer.objects.filter(pk=customer.pk).exists())


class OrderApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.amazon = Channel.objects.get(code="amazon")
        self.customer = Customer.objects.create(name="Anu Thomas")
        self.dino = make_product("DSK-001", base_price=Decimal("149.00"))
        self.cube = make_product("BRN-002", name="Puzzle cube", base_price=Decimal("299.00"))

    def payload(self, ref="402-111", **kw):
        return {
            "channel": self.amazon.pk, "channel_order_ref": ref, "customer": self.customer.pk,
            "items": [
                {"product": self.dino.pk, "qty": 2, "unit_price": "150.00", "gst_rate": "18"},
                {"product": self.cube.pk, "qty": 1},
            ],
            "shipping_fee": "40", **kw,
        }

    def test_owner_and_support_enter_two_item_order(self):
        for i, role in enumerate(("Owner", "Support")):
            self.login(role)
            res = self.client.post("/api/v1/orders/", self.payload(ref=f"402-{i}"), format="json")
            self.assertEqual(res.status_code, 201, res.data)
            self.assertEqual(res.data["order_no"], f"MST-{10001 + i}")
            self.assertEqual(res.data["status"], "new")
            # 300.00 + 299.00; gst 54.00; + 40 shipping
            self.assertEqual(
                (res.data["subtotal"], res.data["gst_amount"], res.data["shipping_fee"], res.data["total"]),
                ("599.00", "54.00", "40.00", "693.00"),
            )
            detail = self.client.get(f"/api/v1/orders/{res.data['id']}/").data
            self.assertEqual(
                [(it["sku"], it["qty"], it["unit_price"]) for it in detail["items"]],
                [("DSK-001", 2, "150.00"), ("BRN-002", 1, "299.00")],
            )

    def test_item_cost_needs_view_costs(self):
        self.login("Owner")
        res = self.client.post("/api/v1/orders/", self.payload(), format="json")
        self.assertIn("unit_cost", res.data["items"][0])
        self.assertIn("unit_cost", self.client.get(f"/api/v1/orders/{res.data['id']}/").data["items"][0])
        for role in ("Support", "Packing"):
            self.login(role)
            detail = self.client.get(f"/api/v1/orders/{res.data['id']}/").data
            self.assertNotIn("unit_cost", detail["items"][0], role)
            cancelled = self.client.post(f"/api/v1/orders/{res.data['id']}/cancel/") if role == "Support" else None
            if cancelled is not None:
                self.assertNotIn("unit_cost", cancelled.data["items"][0])

    def test_production_and_packing_cannot_create(self):
        for role, can_read in (("Production", False), ("Packing", True)):
            self.login(role)
            res = self.client.post("/api/v1/orders/", self.payload(), format="json")
            self.assertEqual(res.status_code, 403, role)
            self.assertEqual(res.data["error"]["code"], "permission_denied")
            self.assertEqual(self.client.get("/api/v1/orders/").status_code, 200 if can_read else 403, role)

    def test_duplicate_ref_returns_409(self):
        self.login("Owner")
        self.assertEqual(self.client.post("/api/v1/orders/", self.payload(), format="json").status_code, 201)
        res = self.client.post("/api/v1/orders/", self.payload(), format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "duplicate_order")

    def test_validation_errors_use_shared_shape(self):
        self.login("Owner")
        res = self.client.post("/api/v1/orders/", self.payload(items=[]), format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertIn("items", res.data["error"]["fields"])
        twice = self.payload(items=[{"product": self.dino.pk, "qty": 1}, {"product": self.dino.pk, "qty": 2}])
        res = self.client.post("/api/v1/orders/", twice, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("items", res.data["error"]["fields"])
        res = self.client.post("/api/v1/orders/", self.payload(items=[{"product": self.dino.pk, "qty": 10001}]), format="json")
        self.assertEqual(res.status_code, 400)
        res = self.client.post("/api/v1/orders/", self.payload(ref=""), format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "channel_order_ref_required")

    def test_filters_and_search(self):
        self.login("Owner")
        self.client.post("/api/v1/orders/", self.payload(ref="402-A"), format="json")
        whatsapp = Channel.objects.get(code="whatsapp")
        other = Customer.objects.create(name="Biju")
        self.client.post(
            "/api/v1/orders/",
            {"channel": whatsapp.pk, "customer": other.pk, "items": [{"product": self.dino.pk, "qty": 1}]},
            format="json",
        )
        SalesOrder.objects.filter(channel=whatsapp).update(status="cancelled")

        def refs(params):
            return [o["channel_order_ref"] for o in self.client.get("/api/v1/orders/", params).data["results"]]

        self.assertEqual(refs({"channel": "amazon"}), ["402-A"])
        self.assertEqual(refs({"channel": self.amazon.pk}), ["402-A"])
        self.assertEqual(refs({"status": "new"}), ["402-A"])
        self.assertEqual(refs({"search": "biju"}), ["MST-10002"])
        self.assertEqual(refs({"search": "MST-10001"}), ["402-A"])

    def test_no_update_or_delete(self):
        self.login("Owner")
        oid = self.client.post("/api/v1/orders/", self.payload(), format="json").data["id"]
        # the deny-by-default role check refuses undeclared actions with 403, and nothing changes
        for res in (
            self.client.patch(f"/api/v1/orders/{oid}/", {"status": "shipped"}, format="json"),
            self.client.delete(f"/api/v1/orders/{oid}/"),
        ):
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.data["error"]["code"], "permission_denied")
        self.assertEqual(SalesOrder.objects.get(pk=oid).status, "new")


class OrderActionApiTests(ApiTestCase):
    def setUp(self):
        from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool

        super().setUp()
        self.dino = make_product("DSK-001", base_price=Decimal("149.00"))
        finished_batch_lot(self.users["Owner"], self.dino, make_printer(), make_spool(), qty=9, good=9)
        self.customer = Customer.objects.create(name="Anu")
        self.amazon = Channel.objects.get(code="amazon")
        self.n = 0

    def new_order(self, qty=2):
        from apps.sales import services

        self.n += 1
        return services.create_order(
            actor=self.users["Owner"], channel=self.amazon, customer=self.customer,
            channel_order_ref=f"402-{self.n}", items=[{"product": self.dino, "qty": qty}],
        ).pk

    def test_owner_and_support_confirm_and_cancel(self):
        for role in ("Owner", "Support"):
            self.login(role)
            oid = self.new_order()
            res = self.client.post(f"/api/v1/orders/{oid}/confirm/")
            self.assertEqual(res.status_code, 200, res.data)
            self.assertEqual(res.data["status"], "ready")
            self.assertEqual(len(res.data["items"]), 1)
            res = self.client.post(f"/api/v1/orders/{oid}/cancel/")
            self.assertEqual((res.status_code, res.data["status"]), (200, "cancelled"))

    def test_production_and_packing_refused(self):
        oid = self.new_order()
        for role in ("Production", "Packing"):
            self.login(role)
            for act in ("confirm", "cancel"):
                res = self.client.post(f"/api/v1/orders/{oid}/{act}/")
                self.assertEqual(res.status_code, 403, (role, act))

    def test_insufficient_stock_shape(self):
        self.login("Support")
        res = self.client.post(f"/api/v1/orders/{self.new_order(qty=20)}/confirm/")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "insufficient_stock")
        self.assertEqual(res.data["error"]["fields"]["items"][0]["shortfall"], 11)

    def test_repeated_idempotency_key_reserves_once(self):
        from apps.inventory.models import StockMovement

        self.login("Owner")
        oid = self.new_order()
        first = self.client.post(f"/api/v1/orders/{oid}/confirm/", HTTP_IDEMPOTENCY_KEY="c-1")
        again = self.client.post(f"/api/v1/orders/{oid}/confirm/", HTTP_IDEMPOTENCY_KEY="c-1")
        self.assertEqual((first.status_code, again.status_code), (200, 200))
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertEqual(StockMovement.objects.filter(movement_type="reserve").count(), 1)
        # without the key a second confirm is refused by the status rule
        self.assertEqual(self.client.post(f"/api/v1/orders/{oid}/confirm/").data["error"]["code"], "wrong_status")

    def test_cancel_retry_with_same_key_replays_success(self):
        self.login("Support")
        oid = self.new_order()
        first = self.client.post(f"/api/v1/orders/{oid}/cancel/", HTTP_IDEMPOTENCY_KEY="x-1")
        again = self.client.post(f"/api/v1/orders/{oid}/cancel/", HTTP_IDEMPOTENCY_KEY="x-1")
        self.assertEqual((first.status_code, again.status_code), (200, 200))
        self.assertEqual(again.data["status"], "cancelled")

    def test_unknown_order_is_404(self):
        self.login("Owner")
        res = self.client.post("/api/v1/orders/999/confirm/")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.data["error"]["code"], "not_found")


class ListingApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.dino = make_product("DSK-001")
        self.cube = make_product("BRN-002", name="Puzzle cube")
        self.amazon = Channel.objects.get(code="amazon")
        self.flipkart = Channel.objects.get(code="flipkart")

    def create(self, product=None, channel=None, **kw):
        body = {"product": (product or self.dino).pk, "channel": (channel or self.amazon).pk,
                "external_id": "B0DINO1234", "price": "199.00", **kw}
        return self.client.post("/api/v1/listings/", body, format="json")

    def test_owner_records_asin_and_price_and_edits_it(self):
        self.login("Owner")
        res = self.create(qty_pushed=50)
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["sku"], res.data["channel_code"], res.data["price"]), ("DSK-001", "amazon", "199.00"))
        self.assertEqual(res.data["qty_pushed"], 0)  # read-only
        lid = res.data["id"]
        res = self.client.patch(f"/api/v1/listings/{lid}/", {"price": "219.00", "external_id": "B0DINO9999"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["price"], res.data["external_id"]), ("219.00", "B0DINO9999"))
        log = AuditLog.objects.get(table_name="sales_channellisting", action="update")
        self.assertEqual(log.before_json["price"], "199.00")
        self.assertEqual(log.after_json["price"], "219.00")
        self.assertTrue(AuditLog.objects.filter(table_name="sales_channellisting", action="create").exists())

    def test_other_roles_refused(self):
        for role in ("Production", "Packing", "Support"):
            self.login(role)
            self.assertEqual(self.client.get("/api/v1/listings/").status_code, 403, role)
            self.assertEqual(self.create().status_code, 403, role)

    def test_duplicate_listing_is_409(self):
        self.login("Owner")
        self.assertEqual(self.create().status_code, 201)
        res = self.create(price="250.00")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "duplicate_listing")
        # the same product on another channel is fine
        self.assertEqual(self.create(channel=self.flipkart).status_code, 201)

    def test_product_and_channel_fixed_and_price_not_negative(self):
        self.login("Owner")
        lid = self.create().data["id"]
        res = self.client.patch(f"/api/v1/listings/{lid}/", {"channel": self.flipkart.pk}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("channel", res.data["error"]["fields"])
        res = self.client.patch(f"/api/v1/listings/{lid}/", {"price": "-1"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.delete(f"/api/v1/listings/{lid}/").status_code, 405)

    def test_inactive_product_or_channel_refused(self):
        self.login("Owner")
        lid = self.create().data["id"]
        self.dino.active = False
        self.dino.save()
        self.flipkart.active = False
        self.flipkart.save()
        res = self.create(product=self.dino, channel=Channel.objects.get(code="whatsapp"))
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "product_inactive"))
        res = self.create(product=self.cube, channel=self.flipkart)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "channel_inactive"))
        # an existing listing of a now-inactive product can still be edited, even with the product echoed back
        res = self.client.patch(f"/api/v1/listings/{lid}/", {"product": self.dino.pk, "price": "180.00"}, format="json")
        self.assertEqual((res.status_code, res.data["price"]), (200, "180.00"))

    def test_patch_without_changes_writes_no_audit_row(self):
        self.login("Owner")
        lid = self.create().data["id"]
        for body in ({}, {"qty_pushed": 5}, {"product": self.dino.pk, "price": "199.00"}):
            self.assertEqual(self.client.patch(f"/api/v1/listings/{lid}/", body, format="json").status_code, 200)
        self.assertFalse(AuditLog.objects.filter(table_name="sales_channellisting", action="update").exists())

    def test_non_ascii_digit_filter_is_not_a_500(self):
        self.login("Owner")
        for param in ("channel", "product"):
            self.assertEqual(self.client.get("/api/v1/listings/", {param: "²"}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/orders/", {"channel": "²"}).status_code, 200)

    def test_filters(self):
        self.login("Owner")
        self.create()
        self.create(channel=self.flipkart, external_id="FSNDINO")
        self.create(product=self.cube, external_id="B0CUBE")

        def ids(params):
            return sorted(r["external_id"] for r in self.client.get("/api/v1/listings/", params).data["results"])

        self.assertEqual(ids({"channel": "flipkart"}), ["FSNDINO"])
        self.assertEqual(ids({"channel": self.amazon.pk}), ["B0CUBE", "B0DINO1234"])
        self.assertEqual(ids({"product": self.cube.pk}), ["B0CUBE"])
        self.assertEqual(ids({"search": "FSN"}), ["FSNDINO"])


class PriceSuggestionApiTests(ApiTestCase):
    def setUp(self):
        from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool

        super().setUp()
        self.dino = make_product("DSK-001")
        finished_batch_lot(self.users["Owner"], self.dino, make_printer(), make_spool(), qty=9, good=9)
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.url = "/api/v1/listings/price-suggestion/"

    def test_owner_gets_breakdown_as_strings(self):
        self.login("Owner")
        res = self.client.get(self.url, {"product": self.dino.pk, "channel": self.whatsapp.pk})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["cost_per_good_unit"], "9.18")
        parts = ("full_unit_cost", "shipping", "profit", "commission", "gst_on_commission", "rounding")
        self.assertEqual(sum(Decimal(res.data[k]) for k in parts), Decimal(res.data["suggested_price"]))
        self.assertTrue(res.data["suggested_price"].endswith("9.00"))

    def test_anonymous_refused(self):
        res = self.client.get(self.url, {"product": self.dino.pk, "channel": self.whatsapp.pk})
        self.assertEqual(res.status_code, 401)

    def test_fees_too_high_is_409(self):
        self.whatsapp.commission_pct = Decimal("90")
        self.whatsapp.save()
        self.login("Owner")
        res = self.client.get(self.url, {"product": self.dino.pk, "channel": self.whatsapp.pk})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "fees_too_high"))

    def test_only_owner(self):
        for role in ("Production", "Packing", "Support"):
            self.login(role)
            res = self.client.get(self.url, {"product": self.dino.pk, "channel": self.whatsapp.pk})
            self.assertEqual(res.status_code, 403, role)

    def test_missing_or_unknown_params_are_400(self):
        self.login("Owner")
        for params in ({}, {"product": self.dino.pk}, {"product": 999, "channel": self.whatsapp.pk}):
            res = self.client.get(self.url, params)
            self.assertEqual(res.status_code, 400, params)
            self.assertEqual(res.data["error"]["code"], "validation_error")

    def test_no_cost_data_is_409(self):
        self.login("Owner")
        res = self.client.get(self.url, {"product": make_product("NEW-001").pk, "channel": self.whatsapp.pk})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_cost_data"))


class QtyToPushTests(ApiTestCase):
    def setUp(self):
        from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool

        super().setUp()
        self.dino = make_product("DSK-001")
        finished_batch_lot(self.users["Owner"], self.dino, make_printer(), make_spool(), qty=5, good=5)
        self.amazon = Channel.objects.get(code="amazon")
        from apps.sales.models import ChannelListing

        self.listing = ChannelListing.objects.create(product=self.dino, channel=self.amazon, price=Decimal("199"))
        self.login("Owner")

    def row(self, params=None):
        res = self.client.get("/api/v1/listings/", params or {})
        self.assertEqual(res.status_code, 200, res.data)
        return {r["sku"]: r for r in res.data["results"]}

    def test_buffer_applied_and_never_below_zero(self):
        from apps.core.models import Setting

        self.assertEqual(self.row()["DSK-001"]["qty_to_push"], 4)  # 5 available, buffer 1
        Setting.objects.create(key="channel_stock_buffer", value="9")
        self.assertEqual(self.row()["DSK-001"]["qty_to_push"], 0)

    def test_figure_drops_after_confirm(self):
        from apps.sales import services

        order = services.create_order(actor=self.users["Owner"], channel=self.amazon,
                                      customer=Customer.objects.create(name="Anu"), channel_order_ref="402-1",
                                      items=[{"product": self.dino, "qty": 2}])
        services.confirm_order(actor=self.users["Owner"], order_id=order.pk)
        self.assertEqual(self.row()["DSK-001"]["qty_to_push"], 2)

    def test_needs_push_filter_and_mark_pushed(self):
        from apps.core.models import AuditLog

        self.assertEqual(list(self.row({"needs_push": "true"})), ["DSK-001"])
        res = self.client.post(f"/api/v1/listings/{self.listing.pk}/mark-pushed/", {}, format="json")
        self.assertEqual(res.status_code, 400)  # qty is required: exactly what was typed on the marketplace
        res = self.client.post(f"/api/v1/listings/{self.listing.pk}/mark-pushed/", {"qty": 4}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["qty_pushed"], res.data["needs_push"]), (4, False))
        self.assertIsNotNone(res.data["last_synced_at"])
        self.assertEqual(self.row({"needs_push": "true"}), {})
        res = self.client.post(f"/api/v1/listings/{self.listing.pk}/mark-pushed/", {"qty": 3}, format="json")
        self.assertEqual((res.data["qty_pushed"], res.data["needs_push"]), (3, True))
        self.assertEqual(AuditLog.objects.filter(table_name="sales_channellisting", after_json__qty_pushed=3).count(), 1)

    def test_made_to_order_listing_has_no_figure(self):
        from apps.sales.models import ChannelListing

        litho = make_product("LTH-A5", tracking_level="unit")
        lst = ChannelListing.objects.create(product=litho, channel=self.amazon, price=Decimal("899"))
        row = self.row()["LTH-A5"]
        self.assertEqual((row["qty_to_push"], row["needs_push"]), (None, False))
        res = self.client.post(f"/api/v1/listings/{lst.pk}/mark-pushed/", {"qty": 1}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_stock_figure"))

    def test_bad_buffer_setting_is_409(self):
        from apps.core.models import Setting

        for bad in ("x", "1.5", "-1"):
            Setting.objects.update_or_create(key="channel_stock_buffer", defaults={"value": bad})
            res = self.client.get("/api/v1/listings/")
            self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "invalid_setting"), bad)

    def test_bad_setting_refused_before_anything_is_saved(self):
        from apps.core.models import AuditLog, Setting

        Setting.objects.create(key="channel_stock_buffer", value="1.5")
        res = self.client.post(f"/api/v1/listings/{self.listing.pk}/mark-pushed/", {"qty": 3}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "invalid_setting"))
        res = self.client.patch(f"/api/v1/listings/{self.listing.pk}/", {"price": "250.00"}, format="json")
        self.assertEqual(res.status_code, 409)
        res = self.client.post("/api/v1/listings/", {"product": make_product("NEW-1").pk,
                                                     "channel": self.amazon.pk, "price": "10"}, format="json")
        self.assertEqual(res.status_code, 409)
        self.listing.refresh_from_db()
        self.assertEqual((self.listing.qty_pushed, self.listing.price, self.listing.last_synced_at),
                         (0, Decimal("199.00"), None))
        self.assertFalse(AuditLog.objects.filter(table_name="sales_channellisting").exists())
        from apps.sales.models import ChannelListing

        self.assertEqual(ChannelListing.objects.count(), 1)

    def test_inactive_product_or_channel_never_needs_push(self):
        self.dino.active = False
        self.dino.save()
        self.assertEqual(self.row({"needs_push": "true"}), {})
        self.dino.active = True
        self.dino.save()
        self.amazon.active = False
        self.amazon.save()
        self.assertEqual(self.row({"needs_push": "true"}), {})

    def test_other_roles_refused(self):
        for role in ("Production", "Packing", "Support"):
            self.login(role)
            res = self.client.post(f"/api/v1/listings/{self.listing.pk}/mark-pushed/", {"qty": 1}, format="json")
            self.assertEqual(res.status_code, 403, role)

    def test_query_count_does_not_grow_with_listings(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from apps.sales.models import ChannelListing

        self.row()  # warm-up: the user's permissions are cached on it after the first request
        with CaptureQueriesContext(connection) as first:
            self.row()
        with CaptureQueriesContext(connection) as first_filtered:
            self.row({"needs_push": "true"})
        for i in range(4):
            ChannelListing.objects.create(product=make_product(f"P-{i}"), channel=self.amazon, price=Decimal("10"))
        with self.assertNumQueries(len(first.captured_queries)):
            self.row()
        with self.assertNumQueries(len(first_filtered.captured_queries)):
            self.row({"needs_push": "true"})
