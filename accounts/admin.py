"""
Django Admin for platform administrators (PRD: "Django Admin for business activation/support").

Admins can activate/deactivate businesses, review partnerships and support users.
Every change made here is recorded automatically by Django in the admin LogEntry
table ("Recent actions"), which gives an audit trail.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Organization, Partnership, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["email"]
    list_display = ["email", "full_name", "email_verified", "is_active", "is_staff", "last_login"]
    list_filter = ["email_verified", "is_active", "is_staff"]
    search_fields = ["email", "full_name"]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "email_verified")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "full_name", "password1", "password2")}),)


@admin.action(description="Activate selected businesses")
def activate(modeladmin, request, queryset):
    """Activate new registrations and email each owner that they can now log in."""
    from django.conf import settings
    from django.core.mail import send_mail
    from django.urls import reverse

    login_url = f"{settings.SITE_URL}{reverse('accounts:login')}"
    for org in queryset.filter(is_active=False).select_related("owner"):
        org.is_active = True
        org.save(update_fields=["is_active", "updated_at"])
        send_mail("Your ClaimBridge business is active",
                  f"Hello,\n\n{org.name} is now active on ClaimBridge. Log in at {login_url}\n\n"
                  "If you have not confirmed your email address yet, use the link in the verification email first.",
                  settings.DEFAULT_FROM_EMAIL, [org.owner.email], fail_silently=True)


@admin.action(description="Deactivate selected businesses")
def deactivate(modeladmin, request, queryset):
    queryset.update(is_active=False)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ["name", "role", "city", "owner", "contact_email", "is_active", "created_at"]
    list_filter = ["role", "is_active", "city"]
    search_fields = ["name", "contact_email", "owner__email", "city"]
    readonly_fields = ["slug", "created_at", "updated_at"]
    actions = [activate, deactivate]


@admin.register(Partnership)
class PartnershipAdmin(admin.ModelAdmin):
    list_display = ["retailer", "manufacturer", "status", "requested_at", "responded_at"]
    list_filter = ["status"]
    search_fields = ["retailer__name", "manufacturer__name"]
    autocomplete_fields = ["retailer", "manufacturer"]
