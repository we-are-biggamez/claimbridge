"""URL routes for warranty lookup and claims."""

from django.urls import path

from . import views

app_name = "warranties"

urlpatterns = [
    path("lookup/", views.search, name="search"),
    path("claims/", views.claim_list, name="claim_list"),
    path("claims/<int:pk>/", views.claim_detail, name="claim_detail"),
    path("claims/<int:pk>/update/", views.claim_update, name="claim_update"),
    path("claims/<int:pk>/attachment/", views.claim_attachment, name="claim_attachment"),
]
