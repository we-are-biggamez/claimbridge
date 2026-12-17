"""URL routes for the sales app."""

from django.urls import path

from . import views

app_name = "sales"  # namespace: {% url 'sales:<name>' %}

urlpatterns = [  # like an Express router: path -> view function
    path("", views.sale_list, name="list"),  # /sales/ -> all sales of this shop
    path("new/", views.pos, name="pos"),  # /sales/new/ -> POS form, registers a sale
    path("api/lookup/", views.product_lookup, name="lookup"),  # JSON: list/search products for pos.js (fetch)
    path("customers/", views.customer_list, name="customer_list"),  # shop's customers
    path("bills/", views.order_list, name="order_list"),  # all bills with totals + profit
    path("bills/<int:pk>/", views.order_detail, name="order"),  # after checkout: every unit, stickers, cards
    path("bills/<int:pk>/print/", views.order_bill, name="order_bill"),  # printable bill for the customer
    path("bills/<int:pk>/<str:kind>.pdf", views.order_document, name="order_document"),  # cards.pdf / stickers.pdf
    path("<int:pk>/", views.sale_detail, name="detail"),  # one sale
    path("<int:pk>/registered/", views.success, name="success"),  # old link -> redirects to the bill
    path("<int:pk>/receipt/", views.receipt, name="receipt"),  # print one unit's card / sticker
    path("<int:pk>/<str:kind>.<str:fmt>", views.document, name="document"),  # e.g. /sales/5/card.pdf, sticker.png, qr.png
]
