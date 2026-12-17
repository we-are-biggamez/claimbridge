"""
Integration settings for retailers: Veevo Tech SMS and SMTP email (PRD FR-07).

Secrets are written with set_sms_api_key()/set_smtp_password(), which encrypt
them before saving. They are never shown again: the page only displays a masked
value such as ••••••••a9F2. Tests may only be sent to the business's own phone
or email address ("authorised address/number only").
"""

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.access import retailer_required
from core.identifiers import normalize_pk_mobile
from core.pagination import paginate

from .forms import EmailSettingsForm, SMSSettingsForm, TestEmailForm, TestSMSForm
from .models import MessageAttempt
from .services import get_settings, send_email, send_sms


@retailer_required
def settings_page(request):
    cfg = get_settings(request.org)  # one settings row per shop
    sms_form = SMSSettingsForm(initial={"sender_id": cfg.sms_sender_id})
    email_form = EmailSettingsForm(initial={"smtp_host": cfg.smtp_host, "smtp_port": cfg.smtp_port, "smtp_username": cfg.smtp_username,
                                            "smtp_from_email": cfg.smtp_from_email or request.org.contact_email,
                                            "send_warranty_email": cfg.send_warranty_email})
    if request.method == "POST":
        section = request.POST.get("section")  # page has several forms; hidden field says which one
        if section == "sms":
            sms_form = SMSSettingsForm(request.POST)
            if sms_form.is_valid():
                if sms_form.cleaned_data["api_key"]:  # blank = keep the saved key
                    cfg.set_sms_api_key(sms_form.cleaned_data["api_key"].strip())
                elif not cfg.sms_configured:
                    sms_form.add_error("api_key", "Enter your API key.")
                if sms_form.is_valid():
                    cfg.sms_sender_id = sms_form.cleaned_data["sender_id"].strip()
                    cfg.save()
                    messages.success(request, "SMS settings saved. Send a test SMS to confirm they work.")
                    return redirect("integrations:settings")
        elif section == "email":
            email_form = EmailSettingsForm(request.POST)
            if email_form.is_valid():
                d = email_form.cleaned_data
                if not d["smtp_password"] and not cfg.smtp_password_encrypted:
                    email_form.add_error("smtp_password", "Enter the SMTP password or app password.")
                else:
                    cfg.smtp_host, cfg.smtp_port, cfg.smtp_username = d["smtp_host"], d["smtp_port"], d["smtp_username"]
                    cfg.smtp_from_email, cfg.send_warranty_email = d["smtp_from_email"], d["send_warranty_email"]
                    if d["smtp_password"]:
                        cfg.set_smtp_password(d["smtp_password"])  # encrypted before save
                    cfg.save()
                    messages.success(request, "Email settings saved. Send a test email to confirm they work.")
                    return redirect("integrations:settings")
        elif section in ("clear_sms", "clear_email"):
            if section == "clear_sms":
                cfg.sms_api_key_encrypted, cfg.sms_sender_id = "", ""
            else:
                cfg.smtp_password_encrypted, cfg.smtp_host, cfg.smtp_username = "", "", ""
            cfg.save()
            messages.info(request, "Credentials removed.")
            return redirect("integrations:settings")

    attempts = MessageAttempt.objects.filter(retailer=request.org)[:8]  # [:8] = LIMIT 8
    return render(request, "integrations/settings.html", {
        "cfg": cfg, "sms_form": sms_form, "email_form": email_form, "attempts": attempts,
        "test_sms_form": TestSMSForm(initial={"to": request.org.phone}), "test_email_form": TestEmailForm(initial={"to": request.org.contact_email}),
        "live": settings.MESSAGING_MODE == "live",
    })


@require_POST
@retailer_required
def test_sms(request):
    form = TestSMSForm(request.POST)
    org = request.org
    if form.is_valid():
        # Only the business's own registered phone may receive test messages.
        if form.cleaned_data["to"] != normalize_pk_mobile(org.phone):
            messages.error(request, "Test SMS can only be sent to your business phone number on your profile.")
        else:
            result = send_sms(org, form.cleaned_data["to"], f"ClaimBridge test message for {org.name}. Your SMS integration works.", purpose="test")
            # pick success/error flash based on the result
            (messages.success if result.ok else messages.error)(request, "Test SMS sent." if result.ok else result.error)
    else:
        messages.error(request, "Enter a valid mobile number.")
    return redirect("integrations:settings")


@require_POST
@retailer_required
def test_email(request):
    form = TestEmailForm(request.POST)
    org = request.org
    if form.is_valid():
        allowed = {org.contact_email.lower(), request.user.email.lower()}  # stop using this as a spam tool
        if form.cleaned_data["to"].lower() not in allowed:
            messages.error(request, "Test emails can only be sent to your business or sign-in email address.")
        else:
            result = send_email(org, form.cleaned_data["to"], "ClaimBridge test email",
                                f"This is a test email from ClaimBridge for {org.name}. Your SMTP settings work.", purpose="test")
            (messages.success if result.ok else messages.error)(request, "Test email sent." if result.ok else result.error)
    else:
        messages.error(request, "Enter a valid email address.")
    return redirect("integrations:settings")


@retailer_required
def message_log(request):
    qs = MessageAttempt.objects.filter(retailer=request.org)
    return render(request, "integrations/log.html", {"page_obj": paginate(request, qs, per_page=25)})


@retailer_required
def outbox(request):
    """
    Developer outbox: ONLY available in simulate mode. Shows the text of simulated
    SMS/emails (including OTP codes and delivery links) so the whole flow can be
    tested on one computer without a real SMS account.
    """
    if settings.MESSAGING_MODE == "live":  # hidden in production
        raise Http404
    qs = MessageAttempt.objects.filter(retailer=request.org, status=MessageAttempt.Status.SIMULATED)
    return render(request, "integrations/outbox.html", {"page_obj": paginate(request, qs, per_page=20)})
