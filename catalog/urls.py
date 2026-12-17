"""URL routes for the catalog app."""

from django.urls import path

from . import views

app_name = "catalog"  # namespace: {% url 'catalog:<name>' %}

urlpatterns = [
    path("products/", views.product_list, name="product_list"),  # manufacturer's products
    path("products/new/", views.product_create, name="product_create"),  # add product
    path("products/<int:pk>/", views.product_detail, name="product_detail"),  # product + stock per retailer
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),  # edit product
    path("products/<int:pk>/toggle/", views.product_toggle, name="product_toggle"),  # POST: activate / deactivate (no delete)
    path("categories/", views.category_list, name="category_list"),  # list + add categories
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),  # rename category
    path("categories/<int:pk>/delete/", views.category_delete, name="category_delete"),  # POST: delete empty category
    path("inventory/", views.inventory, name="inventory"),  # stock held by each retailer
    path("inventory/allocate/", views.allocate, name="allocate"),  # give units to an approved retailer
    path("inventory/<int:pk>/adjust/", views.adjust, name="adjust"),  # correct stock with a reason
    path("inventory/movements/", views.movements, name="movements"),  # stock history (audit trail)
    path("stock/", views.stock, name="stock"),  # retailer's own stock
]
