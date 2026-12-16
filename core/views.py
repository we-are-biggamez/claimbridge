"""Public marketing pages and safe serving of uploaded images."""

import mimetypes
from urllib.parse import urlparse

from django.conf import settings
from django.core.files.storage import default_storage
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
     "text": "Haier Appliances approves Ahmed Electronics and allocates 20 units of Haier-FAN-01."},
    {"num": "02", "photo": "img/photos/store-counter-handover.webp", "title": "Retailer registers the sale",
     "text": "One screen: SKU, customer details, price, pickup or delivery. A unique 12-digit product ID is issued."},
    {"num": "03", "photo": "img/photos/home-delivery.webp", "title": "Customer confirms delivery",
     "text": "The delivery person opens a private SMS link; the customer’s one-time code confirms the handover."},
    {"num": "04", "photo": "img/photos/qr-scan.webp", "title": "Warranty activates, claims flow",
     "text": "The customer scans the QR, verifies CNIC and OTP, downloads the card and can raise a claim."},
]
# The product ID on the landing page is only an illustration. Its QR code opens
# the public "Check a product" page, so scanning it works on any installation.


def landing(request):
    """Public home page (Figma frame "Web / Landing page")."""
    return render(request, "core/landing.html", {
        "categories": LANDING_CATEGORIES,
        "steps": LANDING_STEPS,
        "example_qr_url": f"{settings.SITE_URL}/lookup/",
        "site_host": urlparse(settings.SITE_URL).netloc,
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
    """
    Serve a logo or product photo. Uses Django's storage API, so it works the same
    for the local media/ folder and for a private S3 bucket (MEDIA_STORAGE=s3).
    """
    if not path.startswith(PUBLIC_MEDIA_FOLDERS) or ".." in path or path.startswith("/"):
        raise Http404
    if not default_storage.exists(path):
        raise Http404
    content_type, _ = mimetypes.guess_type(path)
    response = FileResponse(default_storage.open(path, "rb"), content_type=content_type or "application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "public, max-age=86400"   # upload names are unique, so a day of caching is safe
    return response
