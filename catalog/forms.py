"""Forms for products, categories, stock allocation and adjustments."""

from django import forms
from django.core.validators import MaxLengthValidator

from accounts.models import Organization
from accounts.services import approved_retailers

from .models import Category, ProductModel


# ModelForm = form generated from the model's fields; form.save() writes the row
class ProductForm(forms.ModelForm):
    class Meta:
        model = ProductModel
        fields = ["name", "model_name", "sku", "category", "barcode", "description", "image",
                  "warranty_months", "coverage_terms", "trade_price", "retail_price", "is_active"]
        labels = {"name": "Product name", "sku": "Model SKU", "warranty_months": "Warranty duration (months)",
                  "is_active": "Active (can be allocated and sold)"}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            # The data-mirror attributes feed the live preview card on the Add product page.
            "name": forms.TextInput(attrs={"placeholder": "Nova Pedestal Fan", "data-mirror": "#pv-name"}),
            "model_name": forms.TextInput(attrs={"placeholder": "NP-18 Pedestal (18 inch)"}),
            "category": forms.Select(attrs={"data-mirror": "#pv-category"}),
            "coverage_terms": forms.Textarea(attrs={"rows": 5, "maxlength": 1000, "data-counter": "#coverage-count",
                                                    "placeholder": "e.g. Covers motor and electrical faults under normal domestic use. Excludes physical damage, voltage fluctuation damage and unauthorised repair."}),
            "image": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "data-preview": "product-preview"}),
            "sku": forms.TextInput(attrs={"placeholder": "NOV-FAN-01", "style": "text-transform:uppercase",
                                          "data-mirror": "#pv-sku", "data-mirror-format": "SKU {}"}),
            "warranty_months": forms.NumberInput(attrs={"min": 1, "max": 120, "data-mirror": "#pv-warranty",
                                                        "data-mirror-format": "{}-month warranty"}),
            "is_active": forms.CheckboxInput(attrs={"data-badge-toggle": "#pv-status"}),
        }
        help_texts = {
            "trade_price": "What the retailer pays you for one unit. Their cost.",
            "retail_price": "Suggested price for the customer. Filled in on the shop's POS; the shop may discount it.",
            "sku": "Unique within your business. Printed on packaging barcodes.",
            "warranty_months": "Calendar months. Coverage starts at pickup or verified delivery.",
        }

    def __init__(self, *args, manufacturer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.manufacturer = manufacturer
        # Only this manufacturer's categories can be chosen.
        self.fields["category"].queryset = Category.objects.filter(manufacturer=manufacturer)
        self.fields["category"].empty_label = "No category"
        # Coverage terms are limited to 1,000 characters so they fit on the printed warranty card.
        self.fields["coverage_terms"].max_length = 1000
        self.fields["coverage_terms"].validators.append(MaxLengthValidator(1000))

    def clean_sku(self):
        """SKU must be unique within this manufacturer (case-insensitive)."""
        sku = self.cleaned_data["sku"].strip().upper()
        if not sku.replace("-", "").replace("_", "").isalnum():
            raise forms.ValidationError("Use letters, numbers, hyphens and underscores only.")
        clash = ProductModel.objects.filter(manufacturer=self.manufacturer, sku=sku).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError("You already have a product with this SKU.")
        return sku

    def clean(self):
        data = super().clean()
        trade, retail = data.get("trade_price"), data.get("retail_price")
        # a retail price below the price to retailer means the shop loses money on every unit
        if trade is not None and retail is not None and retail and retail < trade:
            self.add_error("retail_price", "The retail price is lower than the price to retailer, so shops would sell at a loss.")
        return data

    def clean_warranty_months(self):
        value = self.cleaned_data["warranty_months"]
        if not 1 <= value <= 120:
            raise forms.ValidationError("Warranty must be between 1 and 120 months.")
        return value


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name"]
        widgets = {"name": forms.TextInput(attrs={"placeholder": "e.g. Fans"})}

    def __init__(self, *args, manufacturer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.manufacturer = manufacturer

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if Category.objects.filter(manufacturer=self.manufacturer, name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This category already exists.")
        return name


# plain Form (not tied to one model); the view passes cleaned_data to the service
class AllocationForm(forms.Form):
    retailer = forms.ModelChoiceField(queryset=Organization.objects.none(), empty_label="Select an approved retailer")
    product = forms.ModelChoiceField(queryset=ProductModel.objects.none(), empty_label="Select a product (SKU)")
    quantity = forms.IntegerField(min_value=1, max_value=100000, widget=forms.NumberInput(attrs={"placeholder": "20"}))
    note = forms.CharField(required=False, max_length=255, label="Reference / note",
                           widget=forms.TextInput(attrs={"placeholder": "e.g. Delivery challan DC-1042"}))
    confirm_received = forms.BooleanField(label="The retailer has physically received these units.")

    def __init__(self, *args, manufacturer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["retailer"].queryset = approved_retailers(manufacturer).order_by("name")  # only approved shops in the dropdown
        self.fields["retailer"].label_from_instance = lambda org: f"{org.name}" + (f" · {org.city}" if org.city else "")
        self.fields["product"].queryset = ProductModel.objects.filter(manufacturer=manufacturer, is_active=True)
        self.fields["product"].label_from_instance = lambda p: f"{p.sku} · {p.name}"


class AdjustmentForm(forms.Form):
    direction = forms.ChoiceField(choices=[("add", "Add units"), ("remove", "Remove units")], widget=forms.RadioSelect, initial="remove")
    quantity = forms.IntegerField(min_value=1, max_value=100000)
    reason = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"placeholder": "e.g. 2 units returned damaged in transit"}))

    def signed_change(self):
        # 'remove 3' -> -3, 'add 3' -> +3
        q = self.cleaned_data["quantity"]
        return q if self.cleaned_data["direction"] == "add" else -q
