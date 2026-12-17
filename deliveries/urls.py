"""URL routes for deliveries (business pages under /deliveries/, public agent page under /d/)."""

from django.urls import path

from . import views

app_name = "deliveries"  # namespace: {% url 'deliveries:<name>' %}

urlpatterns = [
    path("", views.delivery_list, name="list"),  # pending / assigned / delivered
    path("<int:pk>/", views.delivery_detail, name="detail"),  # one delivery + OTP history
    path("<int:pk>/dispatch/", views.delivery_dispatch, name="dispatch"),  # POST: assign rider + SMS private link
    path("<int:pk>/cancel/", views.delivery_cancel, name="cancel"),  # POST: cancel, link stops working
    path("order/<int:order_pk>/new/", views.new_for_order, name="new_for_order"),  # POST: new delivery after a cancel
    path("contacts/", views.contact_list, name="contact_list"),  # shop's delivery riders
    path("contacts/<int:pk>/edit/", views.contact_edit, name="contact_edit"),  # edit rider
    path("contacts/<int:pk>/toggle/", views.contact_toggle, name="contact_toggle"),  # POST: enable / disable rider
]

# The public delivery-person page lives at /d/<token>/ and is routed in config/urls.py (name: delivery_agent).
