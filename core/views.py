"""Public marketing pages and safe serving of uploaded images."""

import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404
from django.shortcuts import render



# Appliance categories and "how it works" steps shown on the landing page.
# Photos live in static/img/photos/ (exported from the Figma file).
LANDING_CATEGORIES = [
    ("Fans", "img/photos/pedestal-fan-white.webp"),
    ("Washing machines", "img/photos/washing-machine.webp"),
    ("Refrigerators", "img/photos/refrigerator.webp"),
    ("Air conditioners", "img/photos/air-conditioner.webp"),
    ("Kitchen appliances", "img/photos/microwave.webp"),
]
LANDING_STEPS = [
    {"num": "01", "photo": "img/photos/factory-line.webp", "title": "Manufacturer allocates stock",
     "text": "Nova Appliances approves City Electronics and allocates 20 units of NOV-FAN-01."},
    {"num": "02", "photo": "img/photos/store-counter-handover.webp", "title": "Retailer registers the sale",
     "text": "One screen: SKU, customer details, price, pickup or delivery. A unique 12-digit product ID is issued."},
    {"num": "03", "photo": "img/photos/home-delivery.webp", "title": "Customer confirms delivery",
     "text": "The delivery person opens a private SMS link; the customer’s one-time code confirms the handover."},
    {"num": "04", "photo": "img/photos/qr-scan.webp", "title": "Warranty activates, claims flow",
     "text": "The customer scans the QR, verifies CNIC and OTP, downloads the card and can raise a claim."},
]
# The example product ID printed on the landing page (it is the seeded demo sale).
DEMO_UNIT_ID = "482017395621"


def landing(request):
    """Public home page (Figma frame "Web / Landing page")."""
    return render(request, "core/landing.html", {
        "categories": LANDING_CATEGORIES,
        "steps": LANDING_STEPS,
        "demo_qr_url": f"{settings.SITE_URL}/p/{DEMO_UNIT_ID}/",
    })


def guide(request):
    """Setup guide: the steps a manufacturer and a retailer follow to go live."""
    return render(request, "core/guide.html")


def privacy(request):
    """Privacy and data use: what is stored, who can see it and how it is protected."""
    return render(request, "core/privacy.html")


def contact(request):
    """Contact page with support addresses (no form: messages go by email)."""
    return render(request, "core/contact.html", {"support_email": settings.DEFAULT_FROM_EMAIL})


# Only these upload folders are public (logos and product photos are shown on public pages).
# Claim attachments are NOT here: they are served by warranties.views.claim_attachment
# after a permission check.
PUBLIC_MEDIA_FOLDERS = ("logos/", "products/")


def public_media(request, path):
    if not path.startswith(PUBLIC_MEDIA_FOLDERS) or ".." in path:
        raise Http404
    file_path = (Path(settings.MEDIA_ROOT) / path).resolve()
    if not str(file_path).startswith(str(Path(settings.MEDIA_ROOT).resolve())) or not file_path.is_file():
        raise Http404
    content_type, _ = mimetypes.guess_type(str(file_path))
    response = FileResponse(open(file_path, "rb"), content_type=content_type or "application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    return response
