"""
Tests for registration, login, email verification, role restrictions and the
manufacturer <-> retailer connection workflow (PRD FR-01).

Run with:  python manage.py test accounts
"""

import re

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts import services
from accounts.models import Organization, Partnership, User
from core.testing import PASSWORD, make_org, make_world


class RegistrationAndLoginTests(TestCase):
    def register(self, role="manufacturer", email="new@brand.test"):
        return self.client.post(reverse("accounts:register", args=[role]), {
            "business_name": "Brand New Co", "store_name": "Brand New Store", "email": email,
            "phone": "0300 1234567", "city": "Karachi", "password1": PASSWORD, "password2": PASSWORD,
            "accept_terms": "on",
        })

    def test_registration_creates_unverified_user_and_organization(self):
        response = self.register()
        self.assertRedirects(response, reverse("accounts:register_done"))
        user = User.objects.get(email="new@brand.test")
        self.assertFalse(user.email_verified)
        self.assertEqual(user.organization.role, Organization.Role.MANUFACTURER)
        self.assertEqual(user.organization.phone, "+923001234567")  # normalised to +92 format
        self.assertFalse(user.organization.is_active)               # waits for activation by the platform team
        self.assertNotEqual(user.password, PASSWORD)                 # stored as a hash, never plain text
        self.assertEqual(len(mail.outbox), 1)                        # verification email sent

    def test_registration_survives_an_unreachable_mail_server(self):
        # e.g. EMAIL_HOST is wrong: Windows raises "[Errno 11001] getaddrinfo failed".
        from unittest import mock
        import socket
        with mock.patch("accounts.views.send_mail", side_effect=socket.gaierror(11001, "getaddrinfo failed")), \
                self.assertLogs("accounts.views", level="ERROR"):
            response = self.register()
        self.assertRedirects(response, reverse("accounts:register_done"))
        self.assertTrue(User.objects.filter(email="new@brand.test").exists())
        page = self.client.get(reverse("accounts:register_done"))
        self.assertContains(page, "couldn’t send the verification email")

    def test_duplicate_email_is_rejected(self):
        self.register()
        response = self.register()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.filter(email="new@brand.test").count(), 1)

    def test_login_requires_verified_email_then_verification_link_works(self):
        self.register(role="retailer")
        login = {"email": "new@brand.test", "password": PASSWORD}
        response = self.client.post(reverse("accounts:login"), login)
        self.assertContains(response, "verify your email")
        self.assertNotIn("_auth_user_id", self.client.session)

        link = re.search(r"https?://\S+/accounts/verify/\S+/", mail.outbox[0].body).group(0)
        path = link.split("://", 1)[1].split("/", 1)[1]
        response = self.client.get("/" + path)
        self.assertContains(response, "Pending activation")
        user = User.objects.get(email="new@brand.test")
        self.assertTrue(user.email_verified)
        self.assertEqual(user.organization.name, "Brand New Store")       # retailer: store name shown to customers
        self.assertEqual(user.organization.legal_name, "Brand New Co")

        # Verified, but the business is not active yet: no login.
        response = self.client.post(reverse("accounts:login"), login)
        self.assertContains(response, "not active")
        self.assertNotIn("_auth_user_id", self.client.session)

        # The platform team activates the business (Django Admin action), then login works.
        Organization.objects.filter(pk=user.organization.pk).update(is_active=True)
        response = self.client.post(reverse("accounts:login"), login)
        self.assertRedirects(response, reverse("dashboard:home"))

    def test_wrong_password_is_rejected_and_throttled(self):
        make_org("owner@x.test", Organization.Role.RETAILER, "X Store")
        for _ in range(5):
            self.client.post(reverse("accounts:login"), {"email": "owner@x.test", "password": "wrong-pass"})
        response = self.client.post(reverse("accounts:login"), {"email": "owner@x.test", "password": PASSWORD})
        self.assertContains(response, "Too many failed attempts")

    def test_open_redirect_is_blocked(self):
        make_org("owner@x.test", Organization.Role.RETAILER, "X Store")
        response = self.client.post(reverse("accounts:login") + "?next=https://evil.example/",
                                    {"email": "owner@x.test", "password": PASSWORD})
        self.assertRedirects(response, reverse("dashboard:home"))


class RoleRestrictionTests(TestCase):
    def setUp(self):
        self.w = make_world()

    def test_anonymous_users_are_sent_to_login(self):
        response = self.client.get(reverse("dashboard:home"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_retailer_cannot_open_manufacturer_pages(self):
        self.client.login(email="owner@city.test", password=PASSWORD)
        for name in ("catalog:product_list", "catalog:inventory", "accounts:partner_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_manufacturer_cannot_open_retailer_pages(self):
        self.client.login(email="owner@nova.test", password=PASSWORD)
        # (sales and delivery lists are shared on purpose: manufacturers see units of their own products.)
        for name in ("sales:pos", "accounts:discover", "integrations:settings", "deliveries:contact_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_manufacturer_sees_only_own_products_sales(self):
        from core.testing import sell
        sell(self.w)
        self.client.login(email="owner@crescent.test", password=PASSWORD)
        self.assertNotContains(self.client.get(reverse("sales:list")), "Nova Pedestal Fan")
        self.client.login(email="owner@nova.test", password=PASSWORD)
        self.assertContains(self.client.get(reverse("sales:list")), "Nova Pedestal Fan")

    def test_both_dashboards_render(self):
        for email in ("owner@nova.test", "owner@city.test"):
            self.client.login(email=email, password=PASSWORD)
            self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)


class PartnershipWorkflowTests(TestCase):
    def setUp(self):
        self.w = make_world(stock=0)

    def test_request_then_approve(self):
        p = services.request_partnership(self.w.other, self.w.nova, "Hello")
        self.assertEqual(p.status, Partnership.Status.PENDING)
        services.respond(p, self.w.nova, approve=True)
        self.assertEqual(Partnership.objects.get(pk=p.pk).status, Partnership.Status.APPROVED)

    def test_both_sides_are_emailed_about_requests(self):
        with self.captureOnCommitCallbacks(execute=True):
            p = services.request_partnership(self.w.other, self.w.nova, "We sell fans in Multan")
        self.assertEqual(mail.outbox[-1].to, [self.w.nova.contact_email])
        self.assertIn("Other Mart", mail.outbox[-1].subject)
        self.assertIn("We sell fans in Multan", mail.outbox[-1].body)
        with self.captureOnCommitCallbacks(execute=True):
            services.respond(p, self.w.nova, approve=True, note="Welcome")
        self.assertEqual(mail.outbox[-1].to, [self.w.other.contact_email])
        self.assertIn("approved", mail.outbox[-1].subject)
        with self.captureOnCommitCallbacks(execute=True):
            services.revoke(Partnership.objects.get(pk=p.pk), self.w.nova, "Contract ended")
        self.assertEqual(mail.outbox[-1].to, [self.w.other.contact_email])
        self.assertIn("ended", mail.outbox[-1].subject)

    def test_mail_failure_does_not_block_a_request(self):
        from unittest import mock
        import socket
        with mock.patch("accounts.emails.send_mail", side_effect=socket.gaierror(11001, "getaddrinfo failed")), \
                self.assertLogs("accounts.emails", level="ERROR"), self.captureOnCommitCallbacks(execute=True):
            p = services.request_partnership(self.w.other, self.w.nova)
        self.assertEqual(Partnership.objects.get(pk=p.pk).status, Partnership.Status.PENDING)

    def test_duplicate_open_request_is_prevented(self):
        services.request_partnership(self.w.other, self.w.nova)
        with self.assertRaises(services.PartnershipError):
            services.request_partnership(self.w.other, self.w.nova)

    def test_can_request_again_after_rejection(self):
        p = services.request_partnership(self.w.other, self.w.nova)
        services.respond(p, self.w.nova, approve=False, note="Not in our region")
        again = services.request_partnership(self.w.other, self.w.nova)
        self.assertEqual(again.status, Partnership.Status.PENDING)

    def test_only_the_addressed_manufacturer_can_respond(self):
        p = services.request_partnership(self.w.other, self.w.nova)
        with self.assertRaises(services.PartnershipError):
            services.respond(p, self.w.crescent, approve=True)

    def test_other_manufacturer_gets_404_on_partnership_page(self):
        p = services.request_partnership(self.w.other, self.w.nova)
        self.client.login(email="owner@crescent.test", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("accounts:partner_detail", args=[p.pk])).status_code, 404)

    def test_approve_through_the_web_page(self):
        p = services.request_partnership(self.w.other, self.w.nova)
        self.client.login(email="owner@nova.test", password=PASSWORD)
        response = self.client.post(reverse("accounts:partner_respond", args=[p.pk]),
                                    {"action": "approve", "note": "", "next": "https://evil.example/"})
        self.assertEqual(response["Location"], reverse("accounts:partner_list"))  # unsafe "next" ignored
        p.refresh_from_db()
        self.assertEqual(p.status, Partnership.Status.APPROVED)

    def test_revoke_and_withdraw(self):
        services.revoke(self.w.partnership, self.w.city, "Closing store")
        self.assertEqual(Partnership.objects.get(pk=self.w.partnership.pk).status, Partnership.Status.REVOKED)
        p = services.request_partnership(self.w.other, self.w.nova)
        services.withdraw(p, self.w.other)
        self.assertEqual(Partnership.objects.get(pk=p.pk).status, Partnership.Status.REJECTED)


class AdminActivationEmailTests(TestCase):
    """The owner is emailed whichever way the platform admin activates a business."""

    def setUp(self):
        self.admin = User.objects.create_superuser(email="root@platform.test", password=PASSWORD)
        self.client.force_login(self.admin)
        self.org = make_org("owner@pending.test", Organization.Role.MANUFACTURER, "Pending Co", is_active=False)

    def test_list_action_emails_the_owner(self):
        self.client.post(reverse("admin:accounts_organization_changelist"),
                         {"action": "activate", "_selected_action": [self.org.pk]})
        self.org.refresh_from_db()
        self.assertTrue(self.org.is_active)
        self.assertEqual([m.to for m in mail.outbox], [["owner@pending.test"]])

    def test_ticking_is_active_on_the_edit_page_emails_the_owner(self):
        url = reverse("admin:accounts_organization_change", args=[self.org.pk])
        form = self.client.get(url).context["adminform"].form
        data = {k: v for k, v in form.initial.items() if v is not None and k not in ("logo",)}
        data.update(is_active="on", owner=self.org.owner.pk)
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        self.org.refresh_from_db()
        self.assertTrue(self.org.is_active)
        self.assertEqual(len(mail.outbox), 1)

    def test_mail_server_failure_is_reported_not_hidden(self):
        from unittest import mock
        import socket
        with mock.patch("accounts.admin.send_mail", side_effect=socket.gaierror(11001, "getaddrinfo failed")), \
                self.assertLogs("accounts.admin", level="ERROR"):
            response = self.client.post(reverse("admin:accounts_organization_changelist"),
                                        {"action": "activate", "_selected_action": [self.org.pk]}, follow=True)
        self.assertContains(response, "could not be sent")
