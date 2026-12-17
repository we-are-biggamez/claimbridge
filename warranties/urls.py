"""URL routes for warranty lookup and claims."""

from django.urls import path

from . import views

app_name = "warranties"  # namespace: {% url 'warranties:<name>' %}

urlpatterns = [
    path("lookup/", views.search, name="search"),  # find a warranty by unit ID
    path("claims/", views.claim_list, name="claim_list"),  # manufacturer's claims inbox
    path("claims/<int:pk>/", views.claim_detail, name="claim_detail"),  # one claim + timeline
    path("claims/<int:pk>/update/", views.claim_update, name="claim_update"),  # POST: change claim status
    path("claims/<int:pk>/attachment/", views.claim_attachment, name="claim_attachment"),  # serves the customer's file (owner only)
]
