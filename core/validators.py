"""
Secure validation for uploaded files.

We never trust the file name or the browser-provided content type alone.
Images are opened with Pillow to prove they are real images, and PDFs must
start with the '%PDF' signature. Size is limited to protect the server.
"""

import os

from django.core.exceptions import ValidationError
from PIL import Image

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _check_size(f):
    if f.size > MAX_UPLOAD_BYTES:
        raise ValidationError("File is too large. The maximum size is 5 MB.")


def validate_image_file(f):
    """Allow only real JPG/PNG/WEBP images up to 5 MB (used for logos and product photos)."""
    _check_size(f)
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in IMAGE_EXTENSIONS:
        raise ValidationError("Upload a JPG, PNG or WEBP image.")
    try:
        pos = f.tell() if hasattr(f, "tell") else 0
        Image.open(f).verify()          # raises if the content is not a valid image
        f.seek(pos)
    except Exception:
        raise ValidationError("The uploaded file is not a valid image.")


def validate_claim_attachment(f):
    """Claims accept a photo of the fault or a PDF document (e.g. a technician note)."""
    _check_size(f)
    ext = os.path.splitext(f.name)[1].lower()
    if ext == ".pdf":
        head = f.read(5)
        f.seek(0)
        if head[:4] != b"%PDF":
            raise ValidationError("The uploaded file is not a valid PDF.")
        return
    validate_image_file(f)
