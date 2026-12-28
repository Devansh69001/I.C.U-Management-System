import json
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from accounts.permissions import any_role, can_discharge, can_manage_alerts, can_manage_patients, can_record_observations
from alerts.models import Alert
from patients.models import Patient, VitalReading

from . import engine, services

# How recently an alert must have been raised/escalated for the browser to treat it as
# "new" and play a sound (older unseen alerts are shown visually without sound).
NOTIFY_WINDOW_SECONDS = 120

SOURCE_SHORT = {'unknown': 'Legacy', 'manual': 'Manual', 'simulator': 'Simulated', 'demo_seed': 'Synthetic'}


def _wants_json(request):
    return (request.headers.get('x-requested-with') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('accept', '')
            or request.content_type == 'application/json')


def _dashboard_data(now=None):
    now = now or timezone.now()
    cfg = services.get_config()
    patients = list(services.monitored_patients())
    summaries = []
    status_counts = {k: 0 for k in ('critical', 'warning', 'stale', 'no_data', 'stable')}
    spark_start = now - timedelta(hours=6)
    for p in patients:
        s = services.patient_summary(p, now=now, cfg=cfg)
        readings = list(VitalReading.objects.filter(patient=p, timestamp__gte=spark_start)
                        .order_by('-timestamp')[:30])[::-1]
        s['spark'] = {
            't': [r.timestamp.isoformat() for r in readings],
            'hr': [r.heart_rate for r in readings],
            'spo2': [r.oxygen_saturation for r in readings],
        }
        status_counts[s['evaluation']['status']] = status_counts.get(s['evaluation']['status'], 0) + 1
        summaries.append(s)
    rank = {'critical': 0, 'warning': 1, 'stale': 2, 'no_data': 3, 'stable': 4}
    summaries.sort(key=lambda s: (rank.get(s['evaluation']['status'], 9), s['room'], s['name']))

    engine_alerts = Alert.objects.exclude(rule_key='').select_related('patient', 'acknowledged_by')
    unresolved = engine_alerts.filter(state__in=Alert.UNRESOLVED_STATES)
    by_sev = {row['severity']: row['n'] for row in unresolved.values('severity').annotate(n=Count('id'))}
    recent_readings = (VitalReading.objects.filter(patient__in=patients).select_related('patient')
                       .order_by('-timestamp', '-id')[:10])
    return {
        'server_time': now.isoformat(),
        'stale_after_minutes': cfg['STALE_AFTER_MINUTES'],
        'counts': {
            'admitted': len(patients),
            'status': status_counts,
            'active_alerts': unresolved.count(),
            'active_critical': by_sev.get('critical', 0),
            'active_warning': by_sev.get('warning', 0),
            'unacknowledged': unresolved.filter(state=Alert.STATE_OPEN).count(),
            'stale_or_missing': status_counts['stale'] + status_counts['no_data'],
        },
        'patients': summaries,
        'recent_readings': [{
            'patient_id': r.patient_id,
            'patient_name': f"{r.patient.first_name} {r.patient.last_name}",
            'timestamp': r.timestamp.isoformat(),
            'hr': r.heart_rate, 'spo2': r.oxygen_saturation,
            'sbp': r.blood_pressure_systolic, 'dbp': r.blood_pressure_diastolic,
            'temp': float(r.temperature) if r.temperature is not None else None,
            'source': SOURCE_SHORT.get(r.source, r.source),
        } for r in recent_readings],
        'recent_alerts': [services.alert_to_dict(a) for a in engine_alerts.order_by('-triggered_at', '-id')[:10]],
    }


@any_role
def dashboard(request):
    data = _dashboard_data()
    return render(request, 'monitoring/dashboard.html', {
        'initial': data,
        'initial_json': data,
        'thresholds': services.get_config()['THRESHOLDS'],
    })


@require_GET
@any_role
def dashboard_api(request):
    return JsonResponse(_dashboard_data())


def _patient_payload(patient, hours):
    now = timezone.now()
    summary = services.patient_summary(patient, now=now)
    start = now - timedelta(hours=hours)
    readings = list(VitalReading.objects.filter(patient=patient, timestamp__gte=start)
                    .order_by('-timestamp', '-id')[:400])[::-1]
    alerts = (Alert.objects.filter(patient=patient).exclude(rule_key='')
              .select_related('patient', 'acknowledged_by').prefetch_related('events__actor')
              .order_by('-triggered_at', '-id')[:30])
    alert_rows = []
    for a in alerts:
        d = services.alert_to_dict(a)
        d['events'] = [{
            'type': e.event_type, 'label': e.get_event_type_display(), 'message': e.message,
            'at': e.created_at.isoformat(),
            'actor': (e.actor.get_full_name() or e.actor.username) if e.actor else 'Monitoring engine',
        } for e in a.events.all()]
        alert_rows.append(d)
    return {
        'server_time': now.isoformat(),
        'hours': hours,
        'patient': summary,
        'history': [{
            'id': r.pk, 't': r.timestamp.isoformat(),
            'hr': r.heart_rate, 'spo2': r.oxygen_saturation,
            'sbp': r.blood_pressure_systolic, 'dbp': r.blood_pressure_diastolic,
            'temp': float(r.temperature) if r.temperature is not None else None,
            'source': r.get_source_display(),
            'by': (r.recorded_by.get_full_name() or r.recorded_by.username) if r.recorded_by else '',
        } for r in readings],
        'alerts': alert_rows,
    }


def _hours_param(request, default=6):
    try:
        return max(1, min(72, int(request.GET.get('hours', default))))
    except (TypeError, ValueError):
        return default


@any_role
def patient_monitor(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    hours = _hours_param(request)
    payload = _patient_payload(patient, hours)
    return render(request, 'monitoring/patient_monitor.html', {
        'patient': patient,
        'payload': payload,
        'hours': hours,
        'can_record': can_record_observations(request.user),
        'can_manage': can_manage_alerts(request.user),
        'can_discharge': can_discharge(request.user),
        'can_edit_patient': can_manage_patients(request.user),
        'thresholds': services.get_config()['THRESHOLDS'],
    })


@require_GET
@any_role
def patient_api(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    return JsonResponse(_patient_payload(patient, _hours_param(request)))


@require_POST
@any_role
def observation_create(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    if not can_record_observations(request.user):
        return JsonResponse({'error': 'Only nurses, doctors or administrators with a clinical profile '
                                      'may record observations.'}, status=403)
    if request.content_type == 'application/json':
        try:
            data = json.loads(request.body or b'{}')
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return JsonResponse({'error': 'Malformed JSON body.'}, status=400)
    else:
        data = request.POST.dict()
    data = {k: data.get(k) for k in engine.VITALS}  # never trust a client-supplied timestamp/source
    try:
        result = services.record_observation(patient, data, user=request.user,
                                             source=VitalReading.SOURCE_MANUAL)
    except services.ObservationError as exc:
        return JsonResponse({'error': 'Please correct the highlighted values.', 'errors': exc.errors}, status=400)
    except services.DuplicateObservation as exc:
        return JsonResponse({'error': 'This identical observation was already saved %s seconds ago (#%s) - it was not '
                                      'saved twice.' % (int((timezone.now() - exc.existing.timestamp).total_seconds()),
                                                         exc.existing.pk),
                             'duplicate_of': exc.existing.pk}, status=409)
    obs = result['observation']
    return JsonResponse({
        'ok': True,
        'observation': {'id': obs.pk, 't': obs.timestamp.isoformat()},
        'evaluation': result['evaluation'].as_dict(),
        'alert_actions': [{'id': a.pk, 'action': action, 'severity': a.severity, 'rule_key': a.rule_key,
                           'reason': a.reason} for a, action in result['alerts']],
    }, status=201)


@require_GET
@any_role
def alerts_feed(request):
    """Unresolved alerts for the browser notifier (read-only; never creates alerts)."""
    qs = (Alert.objects.filter(state__in=Alert.UNRESOLVED_STATES).exclude(rule_key='')
          .select_related('patient', 'acknowledged_by').order_by('-triggered_at', '-id')[:50])
    rows = [services.alert_to_dict(a) for a in qs]
    return JsonResponse({
        'server_time': timezone.now().isoformat(),
        'notify_window_seconds': NOTIFY_WINDOW_SECONDS,
        'alerts': rows,
        'unacknowledged': sum(1 for r in rows if r['state'] == Alert.STATE_OPEN),
    })


def _alert_action(request, pk, action):
    if not request.user.is_authenticated:
        if _wants_json(request):
            return JsonResponse({'error': 'Authentication required.'}, status=401)
        return redirect(f"{reverse('login')}?next={request.path}")
    alert = get_object_or_404(Alert.objects.select_related('patient'), pk=pk)
    if not can_manage_alerts(request.user):
        msg = 'Your account is not permitted to change alert status.'
        if _wants_json(request):
            return JsonResponse({'error': msg}, status=403)
        messages.error(request, msg)
        return redirect('alerts_list')
    note = (request.POST.get('note') or '').strip()[:255]
    changed = alert.acknowledge(request.user, note) if action == 'acknowledge' else alert.resolve(request.user, note)
    alert.refresh_from_db()
    if _wants_json(request):
        return JsonResponse({'ok': True, 'changed': changed, 'alert': services.alert_to_dict(alert)})
    if changed:
        messages.success(request, f"Alert #{alert.pk} {alert.get_state_display().lower()}.")
    else:
        messages.info(request, f"Alert #{alert.pk} was already {alert.get_state_display().lower()}.")
    nxt = request.POST.get('next')
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect('alerts_list')


@require_POST
def alert_acknowledge(request, pk):
    return _alert_action(request, pk, 'acknowledge')


@require_POST
def alert_resolve(request, pk):
    return _alert_action(request, pk, 'resolve')


@any_role
def alert_list(request):
    state = request.GET.get('state', 'active')
    severity = request.GET.get('severity', '')
    qs = (Alert.objects.exclude(rule_key='').select_related('patient', 'acknowledged_by', 'resolved_by')
          .prefetch_related('events__actor'))
    if state == 'active':
        qs = qs.filter(state__in=Alert.UNRESOLVED_STATES)
    elif state in dict(Alert.STATE_CHOICES):
        qs = qs.filter(state=state)
    if severity in dict(Alert.SEVERITY_CHOICES):
        qs = qs.filter(severity=severity)
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(patient__patient_id__icontains=q) | Q(patient__first_name__icontains=q)
                       | Q(patient__last_name__icontains=q) | Q(patient__room_number__iexact=q))
    totals = Alert.objects.exclude(rule_key='').aggregate(
        open=Count('id', filter=Q(state=Alert.STATE_OPEN)),
        acknowledged=Count('id', filter=Q(state=Alert.STATE_ACKNOWLEDGED)),
        resolved=Count('id', filter=Q(state=Alert.STATE_RESOLVED)),
    )
    from .response import alert_timing, targets
    rows = list(qs.order_by('-triggered_at', '-id')[:200])
    for a in rows:
        a.timing = alert_timing(a)
    return render(request, 'alerts/alerts_list.html', {
        'alert_rows': rows, 'q': q,
        'state': state, 'severity': severity, 'totals': totals,
        'can_manage': can_manage_alerts(request.user), 'targets': targets(),
    })


@any_role
def alert_response(request):
    from . import response
    try:
        days = int(request.GET.get('days', 7))
    except ValueError:
        days = 7
    days = days if days in (1, 7, 30) else 7
    severity = request.GET.get('severity', '')
    data = response.summary(days=days, severity=severity)
    return render(request, 'alerts/response.html', {'r': data, 'trend_json': data['trend'],
                                                     'ranges': {1: 'Last 24 hours', 7: 'Last 7 days', 30: 'Last 30 days'}})
