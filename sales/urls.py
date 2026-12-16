"""URL routes for the sales app."""

from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("", views.sale_list, name="list"),
    path("new/", views.pos, name="pos"),
    path("api/lookup/", views.product_lookup, name="lookup"),
    path("customers/", views.customer_list, name="customer_list"),
    path("<int:pk>/", views.sale_detail, name="detail"),
    path("<int:pk>/registered/", views.success, name="success"),
    path("<int:pk>/receipt/", views.receipt, name="receipt"),
    path("<int:pk>/<str:kind>.<str:fmt>", views.document, name="document"),
]
