"""URL routes for the catalog app."""

from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("products/", views.product_list, name="product_list"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/toggle/", views.product_toggle, name="product_toggle"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    path("inventory/", views.inventory, name="inventory"),
    path("inventory/allocate/", views.allocate, name="allocate"),
    path("inventory/<int:pk>/adjust/", views.adjust, name="adjust"),
    path("inventory/movements/", views.movements, name="movements"),
    path("stock/", views.stock, name="stock"),
]
