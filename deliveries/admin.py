from django.contrib import admin

from .models import Delivery, DeliveryContact, OTPChallenge


@admin.register(DeliveryContact)
class DeliveryContactAdmin(admin.ModelAdmin):
    list_display = ["name", "retailer", "mobile", "is_active"]
    list_filter = ["is_active", "retailer"]
    search_fields = ["name", "mobile"]


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ["reference", "order", "contact", "status", "dispatched_at", "delivered_at"]
    list_filter = ["status"]
    search_fields = ["order__sales__unit_id", "contact__name"]
    # Status changes only through the OTP flow: "no manual success override" (PRD FR-05).
    readonly_fields = ["status", "link_digest", "link_expires_at", "dispatched_at", "delivered_at", "delivered_by_name", "cancelled_at"]


@admin.register(OTPChallenge)
class OTPChallengeAdmin(admin.ModelAdmin):
    list_display = ["purpose", "channel", "sent_to", "attempts", "created_at", "consumed_at", "invalidated_at"]
    list_filter = ["purpose", "channel"]
    readonly_fields = [f.name for f in OTPChallenge._meta.fields]

    def has_add_permission(self, request):
        return False
