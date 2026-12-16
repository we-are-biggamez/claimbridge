"""
Authorization helpers: who may open which page.

Authentication  = "who are you?"   (Django login, session cookie)
Authorization   = "what may you do?" (the checks in this file + object-level checks in views)

Every manufacturer/retailer view is wrapped in one of these decorators:

    @manufacturer_required
    def product_list(request): ...

The decorator:
  1. sends anonymous visitors to the login page,
  2. refuses users whose business has the wrong role (HTTP 403),
  3. refuses businesses deactivated by a platform admin,
  4. stores the business on `request.org` so views can filter data with it.

Object-level authorization (e.g. "this sale belongs to YOUR shop") is done in
each view by always filtering querysets with request.org, for example
    get_object_or_404(Sale, pk=pk, retailer=request.org)
so another business's ID simply returns "404 Not Found".
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


def _role_required(role=None):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            org = request.user.organization
            if org is None:
                if request.user.is_staff:
                    return redirect("admin:index")
                raise PermissionDenied("Your account is not linked to a business.")
            if not org.is_active:
                messages.error(request, "Your business account is inactive. Please contact ClaimBridge support.")
                raise PermissionDenied("Business inactive")
            if role and org.role != role:
                raise PermissionDenied("This page is not available for your account type.")
            request.org = org
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


# Any logged-in business owner (manufacturer or retailer)
business_required = _role_required()
manufacturer_required = _role_required("manufacturer")
retailer_required = _role_required("retailer")


def safe_next(request, default):
    """
    Where to go after a form POST.

    Forms may send a hidden "next" field so the user returns to the page they
    came from. That value comes from the browser, so it is only used when it
    points to THIS site (url_has_allowed_host_and_scheme). Otherwise an attacker
    could craft a form that bounces a logged-in user to a phishing site
    ("open redirect"). `default` is a URL name or path used as the fallback.
    """
    from django.shortcuts import resolve_url
    from django.utils.http import url_has_allowed_host_and_scheme

    candidate = request.POST.get("next") or request.GET.get("next")
    if candidate and url_has_allowed_host_and_scheme(candidate, {request.get_host()}, request.is_secure()):
        return candidate
    return resolve_url(default)
