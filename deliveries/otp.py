"""
Shared OTP (one-time password) service, used for:
  * delivery handover  (target = a Delivery)
  * customer warranty portal access  (target = a Sale)

Rules implemented here (PRD section 06):
  * 6-digit code from a cryptographically secure random generator (`secrets`)
  * expires after 5 minutes; 5 wrong attempts per code
  * 60-second cooldown before a resend
  * at most 5 sends and 15 failed attempts per target per 30 minutes
  * IP throttling on top of that
  * only a keyed HMAC digest of the code is stored
  * a new code (or a channel switch) invalidates the previous one
  * validation + consumption happen inside one transaction with a row lock,
    so the same code can never be used twice ("replay").
"""

import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core import ratelimit
from core.crypto import constant_time_equals, hmac_digest

from .models import OTPChallenge


@dataclass
class OTPResult:
    ok: bool
    error: str = ""
    challenge: OTPChallenge | None = None
    wait_seconds: int = 0


def _target_filter(purpose, target):
    """Build the queryset filter that selects all challenges for one delivery/sale."""
    if purpose == OTPChallenge.Purpose.DELIVERY:
        return {"purpose": purpose, "delivery": target}
    return {"purpose": purpose, "sale": target}


def _code_digest(purpose, target_id, code):
    # The purpose and target are mixed into the digest, so a code can never be
    # reused for another purpose or another product.
    return hmac_digest(code, purpose=f"otp:{purpose}:{target_id}")


def generate_code() -> str:
    """Six random digits, e.g. '049213' (leading zeros allowed)."""
    return f"{secrets.randbelow(10 ** settings.OTP_LENGTH):0{settings.OTP_LENGTH}d}"


def check_can_send(purpose, target, ip) -> OTPResult:
    """Apply cooldown, send-count and IP limits before a new code is created."""
    now = timezone.now()
    window_start = now - timedelta(seconds=settings.OTP_WINDOW_SECONDS)
    recent = OTPChallenge.objects.filter(**_target_filter(purpose, target), created_at__gte=window_start)

    last = recent.order_by("-created_at").first()
    if last:
        elapsed = (now - last.created_at).total_seconds()
        if elapsed < settings.OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(settings.OTP_RESEND_COOLDOWN_SECONDS - elapsed) + 1
            return OTPResult(False, f"Please wait {wait} seconds before requesting a new code.", wait_seconds=wait)
    if recent.count() >= settings.OTP_MAX_SENDS_PER_WINDOW:
        return OTPResult(False, "Too many codes were requested. Please try again in 30 minutes or contact support.")
    failures = recent.aggregate(total=Sum("attempts"))["total"] or 0
    if failures >= settings.OTP_MAX_FAILURES_PER_WINDOW:
        return OTPResult(False, "Too many incorrect attempts. Please try again in 30 minutes.")
    if ratelimit.is_limited(f"otp-send-ip:{ip}", 20):
        return OTPResult(False, "Too many requests from this network. Please try again later.")
    return OTPResult(True)


def issue(purpose, target, channel, destination_masked, sender, ip, session_ref=""):
    """
    Create a new code and send it.

    `sender` is a function sender(code) -> SendResult that actually delivers the
    message (SMS or email). If sending fails the new code is invalidated and the
    error is returned, so the caller can show it and let the user retry.
    """
    allowed = check_can_send(purpose, target, ip)
    if not allowed.ok:
        return allowed
    ratelimit.hit(f"otp-send-ip:{ip}", settings.OTP_WINDOW_SECONDS)

    code = generate_code()  # plain code lives only in memory, never saved
    now = timezone.now()
    with transaction.atomic():
        # Invalidate every previous live code for this target (resend / channel switch).
        OTPChallenge.objects.filter(**_target_filter(purpose, target), consumed_at__isnull=True,
                                    invalidated_at__isnull=True).update(invalidated_at=now)
        challenge = OTPChallenge.objects.create(
            **_target_filter(purpose, target), channel=channel, session_ref=session_ref,
            code_digest=_code_digest(purpose, target.pk, code), sent_to=destination_masked,
            expires_at=now + timedelta(seconds=settings.OTP_EXPIRY_SECONDS),
        )

    result = sender(code)  # SMS or email
    if not result.ok:  # send failed -> kill the code so it can't be used
        challenge.invalidated_at = timezone.now()
        challenge.save(update_fields=["invalidated_at"])
        return OTPResult(False, result.error, challenge)
    return OTPResult(True, "", challenge)


def verify(purpose, target, code, ip, session_ref=None) -> OTPResult:
    """
    Check a code typed by the user. Must be called INSIDE transaction.atomic().

    Returns ok=True exactly once for a correct, unexpired, unused code.
    All error messages are deliberately generic.
    """
    if ratelimit.is_limited(f"otp-verify-ip:{ip}", 30):
        return OTPResult(False, "Too many attempts from this network. Please try again later.")
    ratelimit.hit(f"otp-verify-ip:{ip}", settings.OTP_WINDOW_SECONDS)

    window_start = timezone.now() - timedelta(seconds=settings.OTP_WINDOW_SECONDS)
    base = OTPChallenge.objects.filter(**_target_filter(purpose, target))
    failures = base.filter(created_at__gte=window_start).aggregate(total=Sum("attempts"))["total"] or 0
    if failures >= settings.OTP_MAX_FAILURES_PER_WINDOW:
        return OTPResult(False, "Too many incorrect attempts. Please try again in 30 minutes.")

    # select_for_update() locks the row until the transaction ends, so two
    # simultaneous submissions of the same code cannot both succeed.
    query = base.select_for_update().filter(consumed_at__isnull=True, invalidated_at__isnull=True)
    if session_ref is not None:
        query = query.filter(session_ref=session_ref)
    challenge = query.order_by("-created_at").first()  # newest live code

    if challenge is None:
        return OTPResult(False, "No active code. Please request a new code.")
    if challenge.expires_at <= timezone.now():
        return OTPResult(False, "This code has expired. Please request a new code.")
    if challenge.attempts >= settings.OTP_MAX_ATTEMPTS_PER_CODE:
        return OTPResult(False, "Too many incorrect attempts for this code. Please request a new code.")

    code = (code or "").strip()
    if not (code.isdigit() and len(code) == settings.OTP_LENGTH) or not constant_time_equals(
            challenge.code_digest, _code_digest(purpose, target.pk, code)):
        challenge.attempts += 1  # wrong code -> count it
        challenge.save(update_fields=["attempts"])
        left = settings.OTP_MAX_ATTEMPTS_PER_CODE - challenge.attempts
        msg = "Incorrect code." + (f" {left} attempt{'s' if left != 1 else ''} left." if left > 0 else " Please request a new code.")
        return OTPResult(False, msg, challenge)

    challenge.consumed_at = timezone.now()  # mark used -> can't be replayed
    challenge.save(update_fields=["consumed_at"])
    return OTPResult(True, "", challenge)


def invalidate_all(purpose, target):
    """Make every outstanding code for a target unusable (e.g. delivery cancelled or reassigned)."""
    OTPChallenge.objects.filter(**_target_filter(purpose, target), consumed_at__isnull=True,
                                invalidated_at__isnull=True).update(invalidated_at=timezone.now())


def live_challenge(purpose, target, session_ref=None):
    """The current usable challenge, if any (used to show 'code sent to ...' on screen)."""
    q = OTPChallenge.objects.filter(**_target_filter(purpose, target), consumed_at__isnull=True,
                                    invalidated_at__isnull=True, expires_at__gt=timezone.now())
    if session_ref is not None:
        q = q.filter(session_ref=session_ref)
    return q.order_by("-created_at").first()
