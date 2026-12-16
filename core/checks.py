"""
Go-live checks for ClaimBridge, shown by `python manage.py check --deploy`.

Django's own deploy checks cover security headers and cookies. These add the
settings that are specific to ClaimBridge: a wrong value here does not crash
the site, it silently breaks QR codes, emails or SMS for real customers.
"""

from urllib.parse import urlparse

from django.conf import settings
from django.core.checks import Tags, Warning, register

LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "[::1]"}


@register(Tags.security, deploy=True)
def claimbridge_go_live(app_configs, **kwargs):
    problems = []
    site = urlparse(settings.SITE_URL)
    if site.hostname in LOCAL_HOSTS or site.scheme != "https":
        problems.append(Warning(
            "SITE_URL is not a public https address.",
            hint="QR codes, warranty cards and SMS links print SITE_URL. Set it to your domain, e.g. https://claimbridge.pk",
            id="claimbridge.W001",
        ))
    if settings.MESSAGING_MODE != "live":
        problems.append(Warning(
            "MESSAGING_MODE is not 'live', so no real SMS or email is sent.",
            hint="Set MESSAGING_MODE=live in .env.",
            id="claimbridge.W002",
        ))
    if settings.EMAIL_BACKEND.endswith(("console.EmailBackend", "locmem.EmailBackend", "dummy.EmailBackend")):
        problems.append(Warning(
            "Platform emails (verification, password reset, activation) are not sent.",
            hint="Set EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend and the EMAIL_HOST settings in .env.",
            id="claimbridge.W003",
        ))
    if not settings.FIELD_ENCRYPTION_KEY:
        problems.append(Warning(
            "FIELD_ENCRYPTION_KEY is empty, so retailers cannot save SMS or SMTP credentials.",
            hint="Generate one: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"",
            id="claimbridge.W004",
        ))
    if not set(settings.ALLOWED_HOSTS) - LOCAL_HOSTS:
        problems.append(Warning(
            "DJANGO_ALLOWED_HOSTS only lists local addresses.",
            hint="Add your domain, e.g. DJANGO_ALLOWED_HOSTS=claimbridge.pk,www.claimbridge.pk",
            id="claimbridge.W005",
        ))
    if site.hostname and site.hostname not in LOCAL_HOSTS and not any(site.hostname in o for o in settings.CSRF_TRUSTED_ORIGINS):
        problems.append(Warning(
            "Your domain is not in DJANGO_CSRF_TRUSTED_ORIGINS, so forms will fail behind HTTPS.",
            hint=f"Set DJANGO_CSRF_TRUSTED_ORIGINS={site.scheme}://{site.hostname}",
            id="claimbridge.W006",
        ))
    if getattr(settings, "ON_VERCEL", False) and settings.MEDIA_STORAGE != "s3":
        problems.append(Warning(
            "Running on Vercel with uploads saved to the local disk, which Vercel throws away.",
            hint="Set MEDIA_STORAGE=s3 and the S3_* variables for Supabase Storage (see DEPLOYMENT.md).",
            id="claimbridge.W008",
        ))
    from core.demo import DEMO_DOMAIN
    from accounts.models import User
    try:
        if User.objects.filter(email__endswith=DEMO_DOMAIN).exists():
            problems.append(Warning(
                "Demo accounts are still in the database (emails ending in .example).",
                hint="Run: python manage.py remove_demo --yes",
                id="claimbridge.W007",
            ))
    except Exception:  # database not reachable or not migrated yet: Django reports that itself
        pass
    return problems
