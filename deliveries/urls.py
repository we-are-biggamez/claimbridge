"""URL routes for deliveries (business pages under /deliveries/, public agent page under /d/)."""

from django.urls import path

from . import views

app_name = "deliveries"

urlpatterns = [
    path("", views.delivery_list, name="list"),
    path("<int:pk>/", views.delivery_detail, name="detail"),
    path("<int:pk>/dispatch/", views.delivery_dispatch, name="dispatch"),
    path("<int:pk>/cancel/", views.delivery_cancel, name="cancel"),
    path("sale/<int:sale_pk>/new/", views.new_for_sale, name="new_for_sale"),
    path("contacts/", views.contact_list, name="contact_list"),
    path("contacts/<int:pk>/edit/", views.contact_edit, name="contact_edit"),
    path("contacts/<int:pk>/toggle/", views.contact_toggle, name="contact_toggle"),
]

# The public delivery-person page lives at /d/<token>/ and is routed in config/urls.py (name: delivery_agent).
