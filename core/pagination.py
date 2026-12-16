"""Small helper so every list page paginates the same way."""

from django.core.paginator import Paginator


def paginate(request, queryset, per_page=15):
    """Return the requested page of `queryset` (?page=N), never raising for bad numbers."""
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))
