"""
Tests for warranty status rules and the claims lifecycle (PRD FR-08/09).

Run with:  python manage.py test warranties
"""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.dates import add_months
from core.testing import PASSWORD, make_world, sell
from warranties.models import Claim, Warranty
from warranties.services import ClaimError, submit_claim, update_claim_status

ISSUE = "The fan makes a grinding noise at high speed."


class WarrantyStatusTests(TestCase):
    def test_end_date_is_start_plus_duration(self):
        w = make_world()
        sale, _ = sell(w)
        warranty = sale.warranty
        self.assertEqual(warranty.start_date, timezone.localdate())
        # A 12-month warranty starting 16 Dec 2026 ends on 15 Dec 2027.
        self.assertEqual(warranty.end_date, add_months(timezone.localdate(), 12) - timedelta(days=1))

    def test_month_end_dates_are_handled(self):
        from datetime import date
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2028, 1, 31), 1), date(2028, 2, 29))  # leap year

    def test_expired_warranty_status(self):
        w = make_world()
        sale, _ = sell(w)
        # Pretend the sale happened 13 months ago.
        start = timezone.localdate() - timedelta(days=400)
        Warranty.objects.filter(pk=sale.warranty.pk).update(start_date=start, end_date=add_months(start, 12) - timedelta(days=1))
        self.assertEqual(Warranty.objects.get(pk=sale.warranty.pk).status, Warranty.Status.EXPIRED)


class ClaimTests(TestCase):
    def setUp(self):
        self.w = make_world()
        self.sale, _ = sell(self.w)
        self.warranty = self.sale.warranty

    def test_only_one_open_claim_per_warranty(self):
        submit_claim(self.warranty, ISSUE)
        with self.assertRaises(ClaimError):
            submit_claim(self.warranty, ISSUE)

    def test_claim_needs_active_warranty(self):
        pending_sale, _ = sell(self.w, key="d", fulfilment="delivery")
        with self.assertRaises(ClaimError):
            submit_claim(pending_sale.warranty, ISSUE)

    def test_lifecycle_and_rejection_reason(self):
        claim = submit_claim(self.warranty, ISSUE)
        nova = self.w.nova
        update_claim_status(claim, nova, Claim.Status.IN_REVIEW, "", nova.owner)
        with self.assertRaises(ClaimError):
            update_claim_status(claim, nova, Claim.Status.REJECTED, "  ", nova.owner)
        update_claim_status(claim, nova, Claim.Status.REJECTED, "Physical damage is not covered", nova.owner)
        claim.refresh_from_db()
        self.assertEqual(claim.status, Claim.Status.REJECTED)
        self.assertEqual(claim.events.count(), 3)
        with self.assertRaises(ClaimError):   # closed claims cannot be reopened
            update_claim_status(claim, nova, Claim.Status.IN_REVIEW, "", nova.owner)
        submit_claim(self.warranty, ISSUE)      # a new claim is allowed once the old one is closed

    def test_other_manufacturer_cannot_update_or_view(self):
        claim = submit_claim(self.warranty, ISSUE)
        with self.assertRaises(ClaimError):
            update_claim_status(claim, self.w.crescent, Claim.Status.RESOLVED, "x", None)
        self.client.login(email="owner@crescent.test", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("warranties:claim_detail", args=[claim.pk])).status_code, 404)

    def test_manufacturer_claim_page_never_shows_full_cnic(self):
        claim = submit_claim(self.warranty, ISSUE)
        self.client.login(email="owner@nova.test", password=PASSWORD)
        page = self.client.get(reverse("warranties:claim_detail", args=[claim.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "35202")
        self.assertNotContains(page, "1234567")
