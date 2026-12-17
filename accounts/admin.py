"""
Django Admin for platform administrators (PRD: "Django Admin for business activation/support").

Admins can activate/deactivate businesses, review partnerships and support users.
Every change made here is recorded automatically by Django in the admin LogEntry
table ("Recent actions"), which gives an audit trail.
"""

import logging
import smtplib

from django.conf import settings
from django.contrib import admin, messages
from django.core.mail import send_mail
from django.urls import reverse
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Organization, Partnership, User

logger = logging.getLogger(__name__)


@admin.register(User)  # show this model in /admin/
class UserAdmin(BaseUserAdmin):
    # columns, filters and search box on the admin list page
    ordering = ["email"]
    list_display = ["email", "full_name", "email_verified", "is_active", "is_staff", "last_login"]
    list_filter = ["email_verified", "is_active", "is_staff"]
    search_fields = ["email", "full_name"]
    fieldsets = (  # sections on the edit page
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "email_verified")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "full_name", "password1", "password2")}),)


def send_activation_email(org):
    """
    Tell the owner their business is active. Returns True when the email was handed
    to the mail server. Errors are logged and reported in the admin instead of
    being hidden, so the platform team knows when an owner was NOT told.
    """
    login_url = f"{settings.SITE_URL}{reverse('accounts:login')}"
    try:
        send_mail("Your ClaimBridge business is active",
                  f"Hello,\n\n{org.name} is now active on ClaimBridge. Log in at {login_url}\n\n"
                  "If you have not confirmed your email address yet, use the link in the verification email first.",
                  settings.DEFAULT_FROM_EMAIL, [org.owner.email])
    except (OSError, smtplib.SMTPException):
        logger.exception("Activation email to %s could not be sent (check EMAIL_* settings)", org.owner.email)
        return False
    return True


def report_emails(modeladmin, request, sent, failed):
    if sent:
        modeladmin.message_user(request, f"Activation email sent to: {', '.join(sent)}.", messages.SUCCESS)
    if failed:
        modeladmin.message_user(request, f"Activated, but the email could not be sent to: {', '.join(failed)}. "
                                         "Check the EMAIL_ settings in .env and tell these owners yourself.",
                                messages.WARNING)


@admin.action(description="Activate selected businesses")
def activate(modeladmin, request, queryset):
    """Activate new registrations and email each owner that they can now log in."""
    sent, failed = [], []
    # queryset = the rows ticked in the admin list
    for org in queryset.filter(is_active=False).select_related("owner"):
        org.is_active = True
        org.save(update_fields=["is_active", "updated_at"])
        (sent if send_activation_email(org) else failed).append(org.owner.email)  # remember who got the email
    if not sent and not failed:
        modeladmin.message_user(request, "The selected businesses were already active.", messages.INFO)
    report_emails(modeladmin, request, sent, failed)


@admin.action(description="Deactivate selected businesses")
def deactivate(modeladmin, request, queryset):
    queryset.update(is_active=False)  # one UPDATE query; they can't log in any more


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ["name", "role", "city", "owner", "contact_email", "is_active", "created_at"]
    list_filter = ["role", "is_active", "city"]
    search_fields = ["name", "contact_email", "owner__email", "city"]
    readonly_fields = ["slug", "created_at", "updated_at"]
    actions = [activate, deactivate]  # the 'Action' dropdown on the list page

    def save_model(self, request, obj, form, change):
        """Ticking "Is active" on the edit page also emails the owner, like the list action."""
        # read the old value from the DB before saving the new one
        was_active = change and Organization.objects.filter(pk=obj.pk, is_active=True).exists()
        super().save_model(request, obj, form, change)
        if obj.is_active and not was_active:  # just switched on
            ok = send_activation_email(obj)
            report_emails(self, request, [obj.owner.email] if ok else [], [] if ok else [obj.owner.email])


@admin.register(Partnership)
class PartnershipAdmin(admin.ModelAdmin):
    list_display = ["retailer", "manufacturer", "status", "requested_at", "responded_at"]
    list_filter = ["status"]
    search_fields = ["retailer__name", "manufacturer__name"]
    autocomplete_fields = ["retailer", "manufacturer"]
