"""
Tests for the public customer portal (PRD FR-06): the public product page,
CNIC + OTP verification, session binding, and the private pages it unlocks.

Run with:  python manage.py test portal
"""

from unittest import mock

from django.test import Client, TestCase
from django.urls import reverse

from core.testing import CNIC, make_world, sell


class PortalTests(TestCase):
    def setUp(self):
        self.w = make_world()
        self.sale, _ = sell(self.w)
        self.uid = self.sale.unit_id

    def verify_cnic(self, client=None, cnic=CNIC, code="654321"):
        client = client or self.client
        with mock.patch("deliveries.otp.generate_code", return_value=code):
            return client.post(reverse("portal:verify", args=[self.uid]), {"cnic": cnic, "channel": "sms"})

    def test_public_page_shows_product_but_no_personal_data(self):
        page = self.client.get(reverse("portal:product", args=[self.uid]))
        self.assertContains(page, "Nova Pedestal Fan")
        self.assertNotContains(page, "Ahmed Khan")
        self.assertNotContains(page, "1112233")
        self.assertNotContains(page, "35202")

    def test_unknown_unit_id_is_404(self):
        self.assertEqual(self.client.get(reverse("portal:product", args=["999999999999"])).status_code, 404)

    def test_private_pages_need_verification(self):
        for name in ("portal:warranty", "portal:claim"):
            response = self.client.get(reverse(name, args=[self.uid]))
            self.assertRedirects(response, reverse("portal:verify", args=[self.uid]))
        response = self.client.get(reverse("portal:card", args=[self.uid, "pdf"]))
        self.assertEqual(response.status_code, 302)

    def test_wrong_cnic_gives_generic_error(self):
        response = self.verify_cnic(cnic="61101-1111111-1")
        self.assertContains(response, "couldn&#x27;t verify")

    def test_cnic_then_otp_grants_access(self):
        self.assertRedirects(self.verify_cnic(), reverse("portal:code", args=[self.uid]))
        wrong = self.client.post(reverse("portal:code", args=[self.uid]), {"code": "000000"})
        self.assertContains(wrong, "Incorrect code")
        ok = self.client.post(reverse("portal:code", args=[self.uid]), {"code": "654321"})
        self.assertRedirects(ok, reverse("portal:warranty", args=[self.uid]))
        page = self.client.get(reverse("portal:warranty", args=[self.uid]))
        self.assertContains(page, "HELLO AHMED KHAN")
        pdf = self.client.get(reverse("portal:card", args=[self.uid, "pdf"]))
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_code_is_bound_to_the_browser_session_that_requested_it(self):
        self.verify_cnic()
        attacker = Client()
        # The attacker never passed the CNIC step, so the code page sends them back.
        response = attacker.post(reverse("portal:code", args=[self.uid]), {"code": "654321"})
        self.assertRedirects(response, reverse("portal:verify", args=[self.uid]))

    def test_customer_submits_claim_after_verification(self):
        self.verify_cnic()
        self.client.post(reverse("portal:code", args=[self.uid]), {"code": "654321"})
        response = self.client.post(reverse("portal:claim", args=[self.uid]),
                                    {"issue_description": "The fan motor stops after ten minutes of use."})
        self.assertRedirects(response, reverse("portal:warranty", args=[self.uid]))
        self.assertEqual(self.sale.warranty.claims.count(), 1)

    def test_end_session_removes_access(self):
        self.verify_cnic()
        self.client.post(reverse("portal:code", args=[self.uid]), {"code": "654321"})
        self.client.post(reverse("portal:close", args=[self.uid]))
        response = self.client.get(reverse("portal:warranty", args=[self.uid]))
        self.assertEqual(response.status_code, 302)
