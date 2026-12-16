"""
Very small rate limiter built on Django's cache.

How it works: every time an action happens we increase a counter stored
in the cache under a key such as "login-fail:203.0.113.5". The counter
expires after `window` seconds. If the counter is above `limit`, the
action is refused. This protects login, CNIC lookups and OTP checks
against automated guessing.
"""

from django.core.cache import cache


def client_ip(request) -> str:
    """Best-effort client IP address (REMOTE_ADDR is set by the web server)."""
    return request.META.get("REMOTE_ADDR", "unknown")


def hit(key: str, window: int) -> int:
    """Increase the counter for `key` and return its new value."""
    added = cache.add(key, 1, timeout=window)
    if added:
        return 1
    try:
        return cache.incr(key)
    except ValueError:  # key expired between add() and incr()
        cache.set(key, 1, timeout=window)
        return 1


def count(key: str) -> int:
    return cache.get(key, 0)


def is_limited(key: str, limit: int) -> bool:
    return count(key) >= limit


def reset(key: str):
    cache.delete(key)
