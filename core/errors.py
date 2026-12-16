"""
Friendly error pages that match the ClaimBridge design.

Django uses these when DJANGO_DEBUG=false. With DEBUG on, Django shows its own
technical pages instead, so the designed pages can be previewed at
/preview/404/, /preview/403/ and /preview/500/ (development only, see core/urls.py).
"""

from django.http import HttpResponseServerError
from django.shortcuts import render
from django.template.loader import render_to_string


def not_found(request, exception=None):
    return render(request, "errors/error.html", {
        "code": 404, "title": "We can’t find that page",
        "text": "The link may be mistyped, or the page has moved. If you scanned a QR code, check the product ID below.",
    }, status=404)


def forbidden(request, exception=None):
    return render(request, "errors/error.html", {
        "code": 403, "title": "You don’t have access to this page",
        "text": "This page belongs to another business or to a different account type. "
                "Log in with the right account, or go back to your dashboard.",
    }, status=403)


def server_error(request):
    # Rendered WITHOUT the request: no context processors and no database queries,
    # because one of those may be what failed.
    return HttpResponseServerError(render_to_string("errors/500.html"))
