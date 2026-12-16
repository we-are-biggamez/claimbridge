"""Friendly error pages that match the ClaimBridge design (used when DEBUG is False)."""

from django.shortcuts import render


def not_found(request, exception=None):
    return render(request, "errors/error.html", {"code": 404, "title": "Page not found",
                                                 "text": "The page you are looking for doesn't exist or you don't have access to it."}, status=404)


def forbidden(request, exception=None):
    return render(request, "errors/error.html", {"code": 403, "title": "Access denied",
                                                 "text": "Your account doesn't have permission to open this page."}, status=403)


def server_error(request):
    return render(request, "errors/error.html", {"code": 500, "title": "Something went wrong",
                                                 "text": "An unexpected error occurred. Please try again in a moment."}, status=500)
