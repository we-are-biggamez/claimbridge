from django.conf import settings
from django.urls import path

from . import errors

from . import views

app_name = "core"

urlpatterns = [
    path("", views.landing, name="landing"),
    path("setup-guide/", views.guide, name="guide"),
    path("privacy/", views.privacy, name="privacy"),
    path("contact/", views.contact, name="contact"),
]

# Development only: Django shows its own technical error pages while DEBUG is on,
# so these addresses let you see the designed 404 / 403 / 500 pages.
if settings.DEBUG:
    urlpatterns += [
        path("preview/404/", errors.not_found),
        path("preview/403/", errors.forbidden),
        path("preview/500/", errors.server_error),
    ]
