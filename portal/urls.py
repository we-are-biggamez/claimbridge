"""Public customer portal routes. The QR code points to /p/<unit_id>/."""

from django.urls import path

from . import views

app_name = "portal"

urlpatterns = [
    path("lookup/", views.lookup, name="lookup"),
    path("p/<str:unit_id>/", views.product, name="product"),
    path("p/<str:unit_id>/verify/", views.verify, name="verify"),
    path("p/<str:unit_id>/code/", views.code, name="code"),
    path("p/<str:unit_id>/warranty/", views.warranty, name="warranty"),
    path("p/<str:unit_id>/warranty.<str:fmt>", views.card, name="card"),
    path("p/<str:unit_id>/claim/", views.claim_new, name="claim"),
    path("p/<str:unit_id>/close/", views.end_session, name="close"),
]
