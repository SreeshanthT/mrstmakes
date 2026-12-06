"""Store payment mode and contact settings (#233): choice and text settings, the Razorpay check, the public
GET /store/payment/."""
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.core.models import Setting
from apps.core.services import DEFAULTS, parse_setting, store_payment_mode, store_payment_options
from apps.core.tests.factories import make_user

URL = "/api/v1/settings/"
RAZORPAY_READY = {"PAYMENT_GATEWAY": "razorpay", "RAZORPAY_KEY_ID": "rzp_test_x", "RAZORPAY_KEY_SECRET": "s",
                  "RAZORPAY_WEBHOOK_SECRET": "w"}


class PaymentSettingRulesTests(APITestCase):
    def test_choice(self):
        self.assertEqual(parse_setting("store_payment_mode", " razorpay "), "razorpay")
        for bad in ("cash", "", None, 1, True):
            with self.assertRaises(ValueError, msg=bad):
                parse_setting("store_payment_mode", bad)

    def test_text(self):
        self.assertEqual(parse_setting("store_contact_whatsapp", " 919876543210 "), "919876543210")
        self.assertEqual(parse_setting("store_contact_whatsapp", ""), "")
        self.assertEqual(parse_setting("store_contact_whatsapp", None), "")
        self.assertEqual(parse_setting("store_contact_instagram", "mr.st_makes"), "mr.st_makes")
        for key, bad in (("store_contact_whatsapp", "+91 98765"), ("store_contact_whatsapp", "12345"),
                         ("store_contact_whatsapp", 919876543210),
                         ("store_contact_whatsapp", "\u0669\u0661\u0669\u0668\u0667\u0666\u0665\u0664\u0663\u0662"), ("store_contact_instagram", "@mrstmakes"),
                         ("store_contact_instagram", "a" * 31), ("store_contact_instagram", "x y")):
            with self.assertRaises(ValueError, msg=(key, bad)):
                parse_setting(key, bad)

    def test_mode_falls_back_to_offline(self):
        self.assertEqual(store_payment_mode(), "offline")
        Setting.objects.create(key="store_payment_mode", value="broken")
        self.assertEqual(store_payment_mode(), "offline")

    def test_razorpay_mode_falls_back_when_the_gateway_is_no_longer_ready(self):
        Setting.objects.create(key="store_payment_mode", value="razorpay")
        with override_settings(**RAZORPAY_READY):
            self.assertEqual(store_payment_mode(), "razorpay")
        with override_settings(**{**RAZORPAY_READY, "RAZORPAY_KEY_SECRET": ""}), \
                self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.assertEqual(store_payment_mode(), "offline")
        self.assertIn("RAZORPAY_KEY_SECRET", logs.output[0])


class PaymentSettingsApiTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user("owner", "Owner"))

    def patch(self, body):
        return self.client.patch(URL, body, format="json")

    def test_listing_shows_choices_and_text_format(self):
        data = self.client.get(URL).data
        self.assertEqual(data["store_payment_mode"]["choices"], ["offline", "razorpay"])
        self.assertEqual((data["store_payment_mode"]["kind"], data["store_payment_mode"]["value"]),
                         ("choice", "offline"))
        self.assertEqual(data["store_contact_whatsapp"]["kind"], "text")
        self.assertEqual(data["store_contact_whatsapp"]["max_length"], 15)
        self.assertNotIn("min", data["store_contact_whatsapp"])
        self.assertEqual((data["store_offline_unpaid_days"]["kind"], data["store_offline_unpaid_days"]["value"]),
                         ("integer", "7"))

    @override_settings(PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=False)
    def test_razorpay_refused_until_configured(self):
        res = self.patch({"store_payment_mode": "razorpay", "store_contact_whatsapp": "919876543210"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Razorpay is not configured", res.data["error"]["fields"]["store_payment_mode"][0])
        self.assertFalse(Setting.objects.filter(key__in=DEFAULTS).exists())  # nothing saved, not even the valid contact
        with override_settings(**{**RAZORPAY_READY, "RAZORPAY_WEBHOOK_SECRET": ""}):
            res = self.patch({"store_payment_mode": "razorpay"})
            self.assertIn("RAZORPAY_WEBHOOK_SECRET", res.data["error"]["fields"]["store_payment_mode"][0])
        with override_settings(**RAZORPAY_READY):
            res = self.patch({"store_payment_mode": "razorpay"})
            self.assertEqual(res.status_code, 200, res.data)
            self.assertEqual(store_payment_mode(), "razorpay")
        self.assertEqual(Setting.objects.get(key="store_payment_mode").value, "razorpay")
        # switching back to offline needs nothing
        self.assertEqual(self.patch({"store_payment_mode": "offline"}).status_code, 200)

    @override_settings(PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=True)
    def test_fake_gateway_allowed_in_development(self):
        self.assertEqual(self.patch({"store_payment_mode": "razorpay"}).status_code, 200)

    def test_contacts_saved_and_cleared(self):
        self.assertEqual(self.patch({"store_contact_instagram": "mrstmakes"}).status_code, 200)
        self.assertEqual(store_payment_options()["instagram"], "mrstmakes")
        self.assertEqual(self.patch({"store_contact_instagram": ""}).status_code, 200)
        self.assertEqual(store_payment_options()["instagram"], "")


class PublicPaymentOptionsTests(APITestCase):
    def test_public_and_throttled(self):
        from apps.store.views import PaymentOptionsView, PublicStoreView

        self.assertTrue(issubclass(PaymentOptionsView, PublicStoreView))
        self.assertEqual(PaymentOptionsView.throttle_scope, "store_read")
        self.assertEqual(PaymentOptionsView.authentication_classes, [])

    def test_store_reads_mode_and_contacts_without_login(self):
        Setting.objects.create(key="store_contact_whatsapp", value="919876543210")
        res = self.client.get("/api/v1/store/payment/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"mode": "offline", "whatsapp": "919876543210", "instagram": ""})
