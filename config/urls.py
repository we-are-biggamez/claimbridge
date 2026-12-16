"""
Top-level URL configuration: maps URL prefixes to each app's urls.py.

  /                    landing page (core)
  /accounts/...        sign in, registration, settings, partnerships
  /dashboard/...       role-based overview and reports
  /catalog/...         products, categories, stock
  /sales/...           POS, sales, receipts, documents
  /warranties/...      warranty lookup and claims
  /deliveries/...      deliveries and delivery contacts
  /integrations/...    SMS/SMTP settings
  /lookup/, /p/...     public customer portal (QR codes point here)
  /d/<token>/          private delivery-person link
  /admin/              Django Admin for platform administrators
"""

from django.contrib import admin
from django.urls import include, path, re_path

from core.views import public_media
from deliveries.views import agent

admin.site.site_header = "ClaimBridge administration"
admin.site.site_title = "ClaimBridge admin"
admin.site.index_title = "Platform administration"

urlpatterns = [
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("dashboard/", include("dashboard.urls")),
    path("catalog/", include("catalog.urls")),
    path("sales/", include("sales.urls")),
    path("warranties/", include("warranties.urls")),
    path("deliveries/", include("deliveries.urls")),
    path("integrations/", include("integrations.urls")),
    path("d/<str:token>/", agent, name="delivery_agent"),
    path("", include("portal.urls")),
    path("admin/", admin.site.urls),
    # Uploaded logos and product photos (claims are protected and served elsewhere).
    re_path(r"^media/(?P<path>.+)$", public_media, name="media"),
]

handler404 = "core.errors.not_found"
handler403 = "core.errors.forbidden"
handler500 = "core.errors.server_error"
