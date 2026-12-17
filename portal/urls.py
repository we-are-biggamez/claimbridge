"""Public customer portal routes. The QR code points to /p/<unit_id>/."""

from django.urls import path

from . import views

app_name = "portal"  # namespace: {% url 'portal:<name>' %}

urlpatterns = [
    path("lookup/", views.lookup, name="lookup"),  # /lookup/ -> type a 12-digit unit ID
    path("p/<str:unit_id>/", views.product, name="product"),  # public page the QR opens (no private data)
    path("p/<str:unit_id>/verify/", views.verify, name="verify"),  # step 1: CNIC
    path("p/<str:unit_id>/code/", views.code, name="code"),  # step 2: OTP
    path("p/<str:unit_id>/warranty/", views.warranty, name="warranty"),  # private: warranty, delivery, claims
    path("p/<str:unit_id>/warranty.<str:fmt>", views.card, name="card"),  # download warranty card (pdf/png)
    path("p/<str:unit_id>/claim/", views.claim_new, name="claim"),  # submit a claim
    path("p/<str:unit_id>/close/", views.end_session, name="close"),  # end the 30-min portal session
]
