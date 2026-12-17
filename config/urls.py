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

# Root router. include() = app.use(prefix, router) in Express.
urlpatterns = [
    path("", include("core.urls")),                    # public site pages
    path("accounts/", include("accounts.urls")),       # login, register, partners
    path("dashboard/", include("dashboard.urls")),
    path("catalog/", include("catalog.urls")),
    path("sales/", include("sales.urls")),
    path("warranties/", include("warranties.urls")),
    path("deliveries/", include("deliveries.urls")),
    path("integrations/", include("integrations.urls")),
    path("d/<str:token>/", agent, name="delivery_agent"),  # short URL so it fits in the rider SMS
    path("", include("portal.urls")),                  # /lookup/ and /p/<unit_id>/ (customer, no login)
    path("admin/", admin.site.urls),                   # built-in admin panel (superuser)
    # Uploaded logos and product photos (claims are protected and served elsewhere).
    re_path(r"^media/(?P<path>.+)$", public_media, name="media"),
]

# custom error pages (only used when DEBUG=False)
handler404 = "core.errors.not_found"
handler403 = "core.errors.forbidden"
handler500 = "core.errors.server_error"
