"""Alert-response tracking against CONFIGURABLE DEMONSTRATION targets (settings.CAREPULSE_ALERT_TARGETS).

Definitions (documented on the page):
* time to acknowledge = acknowledged_at - triggered_at. triggered_at is reset when an alert escalates
  (and the acknowledgment is cleared), so this measures the response to the CURRENT severity.
* time to resolve     = resolved_at - created_at (whole life of the alert).
* An alert without the needed timestamp has no time - it is never estimated. Open alerts are shown
  with their current waiting time and flagged overdue once the target is exceeded.
The targets are demonstration values, not clinical standards.
"""
from datetime import timedelta
from statistics import median

from django.conf import settings
from django.utils import timezone

from alerts.models import Alert

DEFAULT_TARGETS = {'critical': {'acknowledge': 5, 'resolve': 60}, 'warning': {'acknowledge': 15, 'resolve': 240}}


def targets():
    return getattr(settings, 'CAREPULSE_ALERT_TARGETS', DEFAULT_TARGETS)


def _mins(delta):
    return round(delta.total_seconds() / 60, 1) if delta is not None else None


def alert_timing(a, now=None):
    now = now or timezone.now()
    t = targets().get(a.severity, DEFAULT_TARGETS['warning'])
    ack = _mins(a.acknowledged_at - a.triggered_at) if (a.acknowledged_at and a.triggered_at) else None
    res = _mins(a.resolved_at - a.created_at) if a.resolved_at else None
    waiting_ack = _mins(now - a.triggered_at) if (a.state == Alert.STATE_OPEN and a.triggered_at) else None
    open_for = _mins(now - a.created_at) if a.state != Alert.STATE_RESOLVED else None
    ack_status = ('met' if ack <= t['acknowledge'] else 'late') if ack is not None else (
        ('overdue' if waiting_ack > t['acknowledge'] else 'waiting') if waiting_ack is not None else 'n/a')
    res_status = ('met' if res <= t['resolve'] else 'late') if res is not None else (
        ('overdue' if open_for is not None and open_for > t['resolve'] else 'open'))
    return {'ack_minutes': ack, 'resolve_minutes': res, 'waiting_ack': waiting_ack, 'open_for': open_for,
            'ack_target': t['acknowledge'], 'resolve_target': t['resolve'],
            'ack_status': ack_status, 'resolve_status': res_status}


def _fmt(m):
    if m is None:
        return None
    if m < 1:
        return f"{m * 60:.0f} s"
    if m < 120:
        return f"{m:.0f} min"
    return f"{m / 60:.1f} h"


def summary(days=7, severity='', now=None):
    now = now or timezone.now()
    since = now - timedelta(days=days)
    qs = (Alert.objects.exclude(rule_key='').filter(created_at__gte=since)
          .select_related('patient', 'acknowledged_by', 'resolved_by').order_by('-triggered_at'))
    if severity in ('critical', 'warning'):
        qs = qs.filter(severity=severity)
    rows = [{'a': a, 't': alert_timing(a, now)} for a in qs]
    acks = [r['t']['ack_minutes'] for r in rows if r['t']['ack_minutes'] is not None]
    ress = [r['t']['resolve_minutes'] for r in rows if r['t']['resolve_minutes'] is not None]
    within_ack = sum(1 for r in rows if r['t']['ack_status'] == 'met')
    measured_ack = sum(1 for r in rows if r['t']['ack_status'] in ('met', 'late'))

    # Unresolved alerts regardless of creation date (they may be older than the window).
    unresolved = [{'a': a, 't': alert_timing(a, now)} for a in Alert.objects.exclude(rule_key='')
                  .filter(state__in=Alert.UNRESOLVED_STATES).select_related('patient', 'acknowledged_by')]
    overdue = [r for r in unresolved if r['t']['ack_status'] == 'overdue' or r['t']['resolve_status'] == 'overdue']

    trend = []
    for i in range(min(days, 30) - 1, -1, -1):
        day = timezone.localdate(now) - timedelta(days=i)
        day_rows = [r for r in rows if timezone.localtime(r['a'].created_at).date() == day]
        day_acks = [r['t']['ack_minutes'] for r in day_rows if r['t']['ack_minutes'] is not None]
        trend.append({'day': day.isoformat(), 'raised': len(day_rows), 'acknowledged': len(day_acks),
                      'median_ack': round(median(day_acks), 1) if day_acks else None})
    responders = {}
    for r in rows:
        u = r['a'].acknowledged_by
        if u:
            key = u.get_full_name() or u.username
            responders.setdefault(key, []).append(r['t']['ack_minutes'])
    return {
        'days': days, 'severity': severity, 'rows': rows, 'targets': targets(),
        'n': len(rows), 'median_ack': _fmt(median(acks)) if acks else None,
        'median_resolve': _fmt(median(ress)) if ress else None,
        'within_ack_pct': round(100 * within_ack / measured_ack) if measured_ack else None,
        'measured_ack': measured_ack, 'unresolved': unresolved, 'overdue': overdue,
        'unacknowledged': [r for r in unresolved if r['a'].state == Alert.STATE_OPEN],
        'trend': trend,
        'responders': sorted(((k, len(v), _fmt(median([x for x in v if x is not None])) if any(x is not None for x in v) else None)
                              for k, v in responders.items()), key=lambda x: -x[1]),
    }
