"""
Normalisation and validation of Pakistani identifiers.

* CNIC (Computerized National Identity Card) numbers have 13 digits and are
  often written as 35202-1234567-1. We accept the number with or without
  hyphens and always work with the 13 plain digits internally.
* Mobile numbers are converted to international format (+923001234567),
  which is what SMS providers such as Veevo Tech expect.
"""

import re

from django.core.exceptions import ValidationError

from .crypto import hmac_digest


def normalize_cnic(raw: str) -> str:
    """Return the 13 digits of a CNIC or raise ValidationError."""
    digits = re.sub(r"[\s-]", "", raw or "")
    if not re.fullmatch(r"\d{13}", digits):
        raise ValidationError("Enter a valid 13-digit CNIC (hyphens are optional).")
    return digits


def cnic_digest(cnic_digits: str) -> str:
    """Keyed HMAC of a normalised CNIC. This is the only form in which a CNIC is stored."""
    return hmac_digest(cnic_digits, purpose="cnic")


def normalize_pk_mobile(raw: str) -> str:
    """
    Convert common Pakistani mobile formats to +92XXXXXXXXXX.

    Accepted examples: 03001234567, 3001234567, 923001234567, +92 300 1234567.
    """
    digits = re.sub(r"[^\d+]", "", raw or "")
    if digits.startswith("+"):
        digits = digits[1:]
    if digits.startswith("0092"):
        digits = digits[4:]
    elif digits.startswith("92"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = digits[1:]
    if not re.fullmatch(r"3\d{9}", digits):
        raise ValidationError("Enter a valid Pakistani mobile number, e.g. 0300 1234567.")
    return "+92" + digits


def mask_phone(phone: str) -> str:
    """+923001234567 -> +92 300 ••• 4567 (used when showing where an OTP was sent)."""
    if not phone or len(phone) < 8:
        return phone or ""
    return f"{phone[:3]} {phone[3:6]} ••• {phone[-4:]}"


def mask_email(email: str) -> str:
    """ahmed.khan@example.com -> a•••••••n@example.com"""
    if not email or "@" not in email:
        return email or ""
    name, domain = email.split("@", 1)
    if len(name) <= 2:
        return name[0] + "•@" + domain
    return f"{name[0]}{'•' * (len(name) - 2)}{name[-1]}@{domain}"


def group_unit_id(unit_id: str) -> str:
    """482017395621 -> '482 017 395 621' for easier reading on screen and on print."""
    if not unit_id:
        return ""
    return " ".join(unit_id[i:i + 3] for i in range(0, len(unit_id), 3))
