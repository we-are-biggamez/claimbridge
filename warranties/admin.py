from django.contrib import admin

from .models import Claim, ClaimEvent, Warranty


@admin.register(Warranty)
class WarrantyAdmin(admin.ModelAdmin):
    list_display = ["sale", "product_name", "sku", "duration_months", "start_date", "end_date", "status_label"]
    search_fields = ["sale__unit_id", "sku", "product_name"]
    list_filter = ["duration_months"]
    readonly_fields = ["sale", "product_name", "model_name", "sku", "duration_months", "coverage_terms", "activated_at", "created_at"]


class ClaimEventInline(admin.TabularInline):
    model = ClaimEvent
    extra = 0
    readonly_fields = ["status", "note", "actor", "created_at"]
    can_delete = False


@admin.register(Claim)
class ClaimAdmin(admin.ModelAdmin):
    list_display = ["reference", "warranty", "status", "created_at", "updated_at"]
    list_filter = ["status"]
    search_fields = ["warranty__sale__unit_id", "issue_description"]
    inlines = [ClaimEventInline]
