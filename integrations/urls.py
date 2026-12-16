"""URL routes for retailer integrations."""

from django.urls import path

from . import views

app_name = "integrations"

urlpatterns = [
    path("", views.settings_page, name="settings"),
    path("test-sms/", views.test_sms, name="test_sms"),
    path("test-email/", views.test_email, name="test_email"),
    path("messages/", views.message_log, name="log"),
    path("outbox/", views.outbox, name="outbox"),
]
