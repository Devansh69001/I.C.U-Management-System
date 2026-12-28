from accounts.permissions import (ROLE_LABELS, can_manage_alerts, can_manage_patients,
                                  can_record_observations, get_role)


def critical_alerts(request):
    """Global navigation context: the user's effective role and the unacknowledged-alert badge.

    Alert notifications themselves are driven by real Alert records via
    /monitoring/api/alerts/feed/ (static/js/icu_alerts.js). Menu visibility is only a
    convenience - every view enforces its own role check on the server.
    """
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return {}
    role = get_role(request.user)
    ctx = {
        'user_role': role,
        'user_role_label': ROLE_LABELS.get(role, 'No role'),
        'user_can_record_observations': can_record_observations(request.user),
        'user_can_manage_alerts': can_manage_alerts(request.user),
        'user_can_manage_patients': can_manage_patients(request.user),
        'nav_unacknowledged_alerts': 0,
    }
    if role:
        from alerts.models import Alert
        ctx['nav_unacknowledged_alerts'] = (Alert.objects.exclude(rule_key='')
                                            .filter(state=Alert.STATE_OPEN).count())
    return ctx


def asset_version(request):
    """Cache-busting token for our own JS/CSS: changes whenever any of those files changes, so
    browsers never keep running an outdated script (runserver sends no cache headers)."""
    import os
    from django.conf import settings
    newest = 0
    for sub in ('js', 'css'):
        folder = os.path.join(settings.BASE_DIR, 'static', sub)
        try:
            for name in os.listdir(folder):
                newest = max(newest, int(os.path.getmtime(os.path.join(folder, name))))
        except OSError:
            continue
    return {'asset_version': newest}
