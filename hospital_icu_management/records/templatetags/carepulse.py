from datetime import datetime

from django import template
from django.utils import timezone

register = template.Library()


@register.filter
def isodt(value):
    """Parse an ISO-8601 string (as stored in JSON snapshots) into a local datetime."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return timezone.localtime(dt) if timezone.is_aware(dt) else dt


@register.filter
def get_item(d, key):
    return d.get(key) if isinstance(d, dict) else None


@register.filter
def filesize(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ''
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1048576:.1f} MB"


@register.filter
def person(user, fallback=''):
    """Full name, else username, else fallback - safe when the user is None (unlike
    `x.get_full_name|default:x.username`, whose filter argument raises for a missing user)."""
    if not user:
        return fallback
    return (user.get_full_name() or user.username) if hasattr(user, 'get_full_name') else str(user)
