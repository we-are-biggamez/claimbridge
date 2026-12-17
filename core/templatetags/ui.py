"""
Reusable template tags and filters for the ClaimBridge user interface.

Use them in a template after `{% load ui %}`:

  {% icon "truck" %}                    inline SVG icon (outline style, 20px)
  {% icon "truck" 16 "text-muted" %}    size and extra CSS class
  {% status_badge warranty.status %}    coloured pill for any status value
  {{ sale.unit_id|unit_id }}            482017395621 -> 482 017 395 621
  {{ sale.selling_price|pkr }}          18500 -> PKR 18,500
  {% nav_active "catalog:" %}           returns "is-active" when the current URL is in that namespace

Icons are drawn from simple path data (based on the open-source Lucide icon set, ISC
licence) so the site needs no icon font or external download.
"""

from decimal import Decimal

from django import template
from django.contrib.humanize.templatetags.humanize import intcomma
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from core.identifiers import group_unit_id

register = template.Library()

from core.icons_figma import FIGMA_ICONS  # noqa: E402

# Older icon names used in templates -> the matching icon in the Figma set.
ICON_ALIASES = {
    "shield": "shield-check", "qr": "qr-code", "logout": "log-out", "alert": "alert-triangle",
    "cart": "scan", "barcode": "scan", "handshake": "users", "clipboard": "wrench", "archive": "layers",
    "file": "file-text", "allocation": "layers", "zap": "send", "wallet": "banknote", "tag": "package",
    "trending-up": "history", "pending": "clock",
}

# Each entry is a list of SVG shapes. "c x y r" = circle, "r x y w h rx" = rectangle, otherwise path data.
ICONS = {
    "dashboard": ["r 3 3 7 9 1", "r 14 3 7 5 1", "r 14 12 7 9 1", "r 3 16 7 5 1"],
    "package": ["M16.5 9.4 7.55 4.24", "M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z", "M3.27 6.96 12 12.01l8.73-5.05", "M12 22.08V12"],
    "users": ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "c 9 7 4", "M22 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
    "link": ["M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71", "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"],
    "archive": ["r 2 3 20 5 1", "M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8", "M10 12h4"],
    "cart": ["c 8 21 1", "c 19 21 1", "M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"],
    "receipt": ["M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z", "M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8", "M12 17.5v-11"],
    "shield": ["M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z", "m9 12 2 2 4-4"],
    "truck": ["M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2", "M15 18H9", "M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14", "c 17 18 2", "c 7 18 2"],
    "clipboard": ["r 8 2 8 4 1", "M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2", "M12 11h4", "M12 16h4", "M8 11h.01", "M8 16h.01"],
    "chart": ["M3 3v18h18", "M18 17V9", "M13 17V5", "M8 17v-3"],
    "settings": ["M21 4h-7", "M10 4H3", "M21 12h-9", "M8 12H3", "M21 20h-5", "M12 20H3", "M14 2v4", "M8 10v4", "M16 18v4"],
    "search": ["c 11 11 8", "m21 21-4.3-4.3"],
    "plus": ["M5 12h14", "M12 5v14"],
    "minus": ["M5 12h14"],
    "check": ["M20 6 9 17l-5-5"],
    "x": ["M18 6 6 18", "m6 6 12 12"],
    "chevron-down": ["m6 9 6 6 6-6"],
    "chevron-right": ["m9 18 6-6-6-6"],
    "chevron-left": ["m15 18-6-6 6-6"],
    "arrow-right": ["M5 12h14", "m12 5 7 7-7 7"],
    "arrow-left": ["M19 12H5", "m12 19-7-7 7-7"],
    "download": ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "M7 10l5 5 5-5", "M12 15V3"],
    "upload": ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "m17 8-5-5-5 5", "M12 3v12"],
    "printer": ["M6 9V2h12v7", "M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2", "r 6 14 12 8 0"],
    "qr": ["r 3 3 5 5 1", "r 16 3 5 5 1", "r 3 16 5 5 1", "M21 16h-3a2 2 0 0 0-2 2v3", "M21 21v.01", "M12 7v3a2 2 0 0 1-2 2H7", "M3 12h.01", "M12 3h.01", "M12 16v.01", "M16 12h1", "M21 12v.01", "M12 21v-1"],
    "logout": ["M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4", "m16 17 5-5-5-5", "M21 12H9"],
    "user": ["M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2", "c 12 7 4"],
    "building": ["r 4 2 16 20 2", "M9 22v-4h6v4", "M8 6h.01", "M16 6h.01", "M12 6h.01", "M12 10h.01", "M12 14h.01", "M16 10h.01", "M16 14h.01", "M8 10h.01", "M8 14h.01"],
    "store": ["m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7", "M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8", "M15 22v-4a2 2 0 0 0-2-2h-2a2 2 0 0 0-2 2v4", "M2 7h20", "M22 7v3a2 2 0 0 1-2 2a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 16 12a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 12 12a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 8 12a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 4 12a2 2 0 0 1-2-2V7"],
    "factory": ["M2 20a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8l-7 5V8l-7 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z", "M17 18h1", "M12 18h1", "M7 18h1"],
    "mail": ["r 2 4 20 16 2", "m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"],
    "phone": ["M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"],
    "message": ["M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"],
    "map-pin": ["M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0", "c 12 10 3"],
    "clock": ["c 12 12 10", "M12 6v6l4 2"],
    "calendar": ["r 3 4 18 18 2", "M16 2v4", "M8 2v4", "M3 10h18"],
    "alert": ["m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3", "M12 9v4", "M12 17h.01"],
    "info": ["c 12 12 10", "M12 16v-4", "M12 8h.01"],
    "check-circle": ["c 12 12 10", "m9 12 2 2 4-4"],
    "x-circle": ["c 12 12 10", "m15 9-6 6", "m9 9 6 6"],
    "lock": ["r 3 11 18 11 2", "M7 11V7a5 5 0 0 1 10 0v4"],
    "key": ["M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1 0-4-4z", "c 16.5 7.5 .5"],
    "menu": ["M4 6h16", "M4 12h16", "M4 18h16"],
    "eye-off": ["M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49", "M14.084 14.158a3 3 0 0 1-4.242-4.242", "M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143", "m2 2 20 20"],
    "eye": ["M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0", "c 12 12 3"],
    "edit": ["M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z", "m15 5 4 4"],
    "trash": ["M3 6h18", "M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6", "M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"],
    "refresh": ["M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8", "M21 3v5h-5", "M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16", "M8 16H3v5"],
    "send": ["M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z", "m21.854 2.147-10.94 10.939"],
    "copy": ["r 8 8 14 14 2", "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"],
    "external": ["M15 3h6v6", "M10 14 21 3", "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"],
    "tag": ["M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z", "c 7.5 7.5 .5"],
    "layers": ["m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z", "m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65", "m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"],
    "barcode": ["M3 7V5a2 2 0 0 1 2-2h2", "M17 3h2a2 2 0 0 1 2 2v2", "M21 17v2a2 2 0 0 1-2 2h-2", "M7 21H5a2 2 0 0 1-2-2v-2", "M8 7v10", "M12 7v10", "M17 7v10"],
    "smartphone": ["r 5 2 14 20 2", "M12 18h.01"],
    "inbox": ["M22 12h-6l-2 3h-4l-2-3H2", "M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"],
    "trending-up": ["M22 7 13.5 15.5 8.5 10.5 2 17", "M16 7h6v6"],
    "history": ["M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8", "M3 3v5h5", "M12 7v5l4 2"],
    "ban": ["c 12 12 10", "m4.9 4.9 14.2 14.2"],
    "more": ["c 12 12 1", "c 19 12 1", "c 5 12 1"],
    "file": ["M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z", "M14 2v4a2 2 0 0 0 2 2h4", "M10 9H8", "M16 13H8", "M16 17H8"],
    "wallet": ["r 2 6 20 12 2", "c 12 12 2", "M6 12h.01M18 12h.01"],
    "filter": ["M22 3H2l8 9.46V19l4 2v-8.54L22 3z"],
    "globe": ["c 12 12 10", "M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20", "M2 12h20"],
    "zap": ["M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"],
    "handshake": ["m11 17 2 2a1 1 0 1 0 3-3", "m14 14 2.5 2.5a1 1 0 1 0 3-3l-3.88-3.88a3 3 0 0 0-4.24 0l-.88.88a1 1 0 1 1-3-3l2.81-2.81a5.79 5.79 0 0 1 7.06-.87l.47.28a2 2 0 0 0 1.42.25L21 4", "m21 3 1 11h-2", "M3 3 2 14l6.5 6.5a1 1 0 1 0 3-3", "M3 4h8"],
}


def _shape(spec):
    parts = spec.split()
    if parts[0] == "c":
        return f'<circle cx="{parts[1]}" cy="{parts[2]}" r="{parts[3]}"/>'
    if parts[0] == "r":
        return f'<rect x="{parts[1]}" y="{parts[2]}" width="{parts[3]}" height="{parts[4]}" rx="{parts[5]}"/>'
    return f'<path d="{spec}"/>'


@register.simple_tag
def icon(name, size=20, css_class=""):
    """
    Inline SVG icon. Icons from the Figma design (core/icons_figma.py) are used first;
    a few extra pictograms that the design does not define fall back to ICONS below.
    """
    figma_name = ICON_ALIASES.get(name, name)
    if figma_name in FIGMA_ICONS:
        return mark_safe(
            f'<svg class="icon {css_class}" width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="currentColor" aria-hidden="true">{FIGMA_ICONS[figma_name]}</svg>'
        )
    shapes = "".join(_shape(s) for s in ICONS.get(name, ICONS["info"]))
    return mark_safe(
        f'<svg class="icon {css_class}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true">{shapes}</svg>'
    )


# Status value -> (label override, colour variant). Colours are defined in app.css (.badge--*).
BADGES = {
    # Colour meanings from the design system ("Status badge"):
    # neutral = pending/draft, info = assigned/in review, success = active/delivered/approved/resolved,
    # warning = provisional/expiring/not configured, danger = rejected/failed/cancelled/expired,
    # teal = submitted/connected.
    "pending": "gray", "draft": "gray", "inactive": "gray", "assigned": "blue", "delivered": "green",
    "cancelled": "red", "approved": "green", "rejected": "red", "revoked": "red",
    "active": "green", "expired": "red", "expiring": "amber", "not_configured": "amber",
    "submitted": "teal", "connected": "teal", "in_review": "blue", "resolved": "green",
    "sent": "green", "simulated": "blue", "failed": "red",
    "pickup": "gray", "delivery": "blue",
    "allocation": "green", "adjustment": "amber", "sale": "blue",
}


@register.simple_tag
def status_badge(status, label=None):
    value = str(status)
    text = label or value.replace("_", " ").capitalize()
    variant = BADGES.get(value, "gray")
    return format_html('<span class="badge badge--{}"><span class="badge__dot"></span>{}</span>', variant, text)


@register.filter
def unit_id(value):
    return group_unit_id(str(value or ""))


@register.filter
def pkr(value):
    """Format a number as Pakistani rupees without decimals for whole amounts."""
    if value in (None, ""):
        return "—"
    value = Decimal(value)
    text = intcomma(int(value)) if value == value.to_integral() else intcomma(f"{value:.2f}")
    return f"PKR {text}"


@register.filter
def secret(value, mask="PKR •••••"):
    """
    Hide a private amount (cost, profit, sales value) until the owner presses
    "Show amounts" in the top bar, so a customer at the counter can't read it.
      {{ order.profit|pkr|secret }}
    The real value is in the page; static/js/app.js only toggles a class on <body>.
    """
    return format_html('<span class="secret" data-mask="{}"><span class="secret__v">{}</span></span>', mask, value)


@register.simple_tag(takes_context=True)
def nav_active(context, *prefixes):
    """Return 'is-active' when the current view's URL name starts with one of the prefixes."""
    match = getattr(context.get("request"), "resolver_match", None)
    if not match:
        return ""
    full = f"{match.namespace}:{match.url_name}"
    return "is-active" if any(full.startswith(p) for p in prefixes) else ""


@register.simple_tag(takes_context=True)
def nav_tab(context, url_name, *tabs, default=False):
    """
    Like nav_active, but for one page that has tabs (?tab=...). Used by the
    sidebar where "Retailer requests" and "Retail partners" open the same page
    on different tabs. default=True means "active when no tab is given".
    """
    request = context.get("request")
    match = getattr(request, "resolver_match", None)
    if not match or f"{match.namespace}:{match.url_name}" != url_name:
        return ""
    tab = request.GET.get("tab", "")
    return "is-active" if tab in tabs or (default and not tab) else ""


@register.simple_tag(takes_context=True)
def query_transform(context, **kwargs):
    """Keep current GET filters when building pagination links: ?{% query_transform page=2 %}"""
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            query.pop(key, None)
        else:
            query[key] = value
    return query.urlencode()


@register.filter
def percent(part, whole):
    try:
        return round(int(part) * 100 / int(whole)) if int(whole) else 0
    except (TypeError, ValueError):
        return 0


@register.simple_tag
def qr_svg(data, size=160):
    """
    Inline SVG QR code for `data` (used on the landing page and print previews).
    The qrcode library builds the matrix; we draw one <path> so it stays sharp
    at any size and needs no image file.
    """
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M

    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, border=0)
    qr.add_data(str(data))
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    parts = [f"M{x} {y}h1v1h-1z" for y, row in enumerate(matrix) for x, on in enumerate(row) if on]
    svg = (f'<svg class="qr" width="{size}" height="{size}" viewBox="0 0 {n} {n}" shape-rendering="crispEdges" '
           f'role="img" aria-label="QR code"><path fill="#0F172A" d="{"".join(parts)}"/></svg>')
    return mark_safe(svg)


@register.filter
def phone(value):
    """Format a stored +92 number for display: +923001112233 -> "+92 300 1112233"."""
    s = str(value or "")
    if s.startswith("+92") and len(s) == 13 and s[1:].isdigit():
        return f"+92 {s[3:6]} {s[6:]}"
    return s


@register.filter
def chart_total(chart):
    """Sum of the bar values; 0 means the chart has nothing to show yet."""
    return sum(bar["value"] for bar in chart or [])
