"""
Small cryptography helpers used across ClaimBridge.

Three different techniques are used, each for a different reason:

1. Keyed HMAC digests (hmac_digest)
   Used for CNIC numbers and OTP codes. A digest is a one-way fingerprint:
   we can check "does the CNIC the customer typed match the stored one?"
   without ever storing the real CNIC. The secret key (HMAC_SECRET_KEY)
   lives outside the database, so a stolen database alone cannot be used
   to brute-force the 13-digit CNIC values.

2. Plain SHA-256 digests (token_digest)
   Used for delivery-link tokens. The token is already a long random value,
   so a simple hash is enough; we only store the hash, so the link cannot be
   rebuilt from the database.

3. Reversible encryption (encrypt_secret / decrypt_secret)
   Used for retailer SMS API keys and SMTP passwords, because ClaimBridge
   must be able to read them again to send messages. Fernet (AES + HMAC)
   from the `cryptography` package is used with FIELD_ENCRYPTION_KEY.
"""

import base64
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def hmac_digest(value: str, purpose: str = "") -> str:
    """Return a hex HMAC-SHA256 of `value`. `purpose` separates digests used for different things."""
    key = settings.HMAC_SECRET_KEY.encode()
    message = f"{purpose}:{value}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two strings without leaking timing information (prevents timing attacks)."""
    return hmac.compare_digest(a.encode(), b.encode())


def token_digest(token: str) -> str:
    """SHA-256 fingerprint of a random URL token (delivery links)."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_url_token() -> str:
    """A cryptographically random, URL-safe token (about 256 bits of randomness)."""
    return secrets.token_urlsafe(32)


def _fernet() -> Fernet:
    key = settings.FIELD_ENCRYPTION_KEY
    if not key:
        if not settings.DEBUG:
            raise RuntimeError("FIELD_ENCRYPTION_KEY must be set in production.")
        # Development fallback: derive a stable key from SECRET_KEY so local setup stays simple.
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest()).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_secret(plain: str) -> str:
    """Encrypt a secret (API key / password) for storage. Empty input stays empty."""
    if not plain:
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    """Decrypt a stored secret. Returns '' if the value is empty or cannot be decrypted."""
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""


def mask_secret(plain: str) -> str:
    """Show only the last 4 characters of a secret, e.g. '••••••••a9F2'."""
    if not plain:
        return ""
    return "•" * 8 + plain[-4:]
