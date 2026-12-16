from django.contrib import admin

from .models import MessageAttempt, RetailerMessagingSettings


@admin.register(RetailerMessagingSettings)
class RetailerMessagingSettingsAdmin(admin.ModelAdmin):
    list_display = ["retailer", "sms_configured", "email_configured", "updated_at"]
    # Encrypted secrets are excluded entirely: admins cannot read or copy them.
    exclude = ["sms_api_key_encrypted", "smtp_password_encrypted"]


@admin.register(MessageAttempt)
class MessageAttemptAdmin(admin.ModelAdmin):
    list_display = ["created_at", "retailer", "purpose", "channel", "recipient_masked", "status"]
    list_filter = ["status", "channel", "purpose"]
    exclude = ["body", "recipient_full"]
    readonly_fields = ["retailer", "purpose", "channel", "recipient_masked", "status", "provider_message", "created_at"]
