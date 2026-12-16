from django.contrib import admin

from .models import Category, ProductModel, RetailStock, StockMovement


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "manufacturer"]
    search_fields = ["name", "manufacturer__name"]


@admin.register(ProductModel)
class ProductModelAdmin(admin.ModelAdmin):
    list_display = ["sku", "name", "manufacturer", "category", "warranty_months", "is_active"]
    list_filter = ["is_active", "manufacturer", "category"]
    search_fields = ["sku", "name", "model_name", "barcode"]


class StockMovementInline(admin.TabularInline):
    model = StockMovement
    extra = 0
    can_delete = False
    readonly_fields = ["kind", "quantity", "available_after", "reason", "actor", "sale", "created_at"]


@admin.register(RetailStock)
class RetailStockAdmin(admin.ModelAdmin):
    list_display = ["product", "retailer", "allocated", "sold", "available", "updated_at"]
    list_filter = ["retailer", "product__manufacturer"]
    search_fields = ["product__sku", "retailer__name"]
    # Counters must only change through allocate/adjust/sale services, which keep history.
    readonly_fields = ["allocated", "sold", "available"]
    inlines = [StockMovementInline]


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ["created_at", "kind", "quantity", "available_after", "stock", "actor"]
    list_filter = ["kind"]
    search_fields = ["stock__product__sku", "stock__retailer__name", "reason"]

    def has_change_permission(self, request, obj=None):
        return False  # history is append-only
