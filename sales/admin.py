from django.contrib import admin

from .models import Customer, Sale


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ["full_name", "retailer", "masked_mobile", "cnic_last4", "created_at"]
    search_fields = ["full_name", "retailer__name"]
    list_filter = ["retailer"]
    # The CNIC digest is a secret-derived fingerprint: visible for support, never editable.
    readonly_fields = ["cnic_digest", "cnic_last4", "consent_at", "created_at", "updated_at"]


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ["unit_id", "reference", "product", "retailer", "fulfilment", "selling_price", "created_at"]
    list_filter = ["fulfilment", "payment_method", "retailer", "product__manufacturer"]
    search_fields = ["unit_id", "product__sku", "customer__full_name", "retailer__name"]
    readonly_fields = ["unit_id", "idempotency_key", "created_at"]
    date_hierarchy = "created_at"
