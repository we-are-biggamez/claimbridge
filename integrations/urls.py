"""URL routes for retailer integrations."""

from django.urls import path

from . import views

app_name = "integrations"  # namespace: {% url 'integrations:<name>' %}

urlpatterns = [
    path("", views.settings_page, name="settings"),  # shop's SMS + SMTP settings
    path("test-sms/", views.test_sms, name="test_sms"),  # POST: send a test SMS
    path("test-email/", views.test_email, name="test_email"),  # POST: send a test email
    path("messages/", views.message_log, name="log"),  # every SMS/email attempt
    path("outbox/", views.outbox, name="outbox"),  # dev outbox (MESSAGING_MODE=simulate)
]
