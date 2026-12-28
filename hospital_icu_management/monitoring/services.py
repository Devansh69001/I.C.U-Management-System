"""Django integration for the early-warning engine.

Workflow implemented here:
    observation received -> validation -> persisted (VitalReading) -> evaluation
    -> alert created / updated / escalated (Alert + AlertEvent) -> available to the
    notification feed -> acknowledgment -> resolution or continued monitoring.

Alerts are only created or changed when a NEW observation is recorded. Page loads
and polling only read data, so refreshing can never create duplicate alerts.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from alerts.models import Alert, AlertEvent
from patients.models import Patient, VitalReading

from . import engine


def get_config():
    return engine.build_config(getattr(settings, 'ICU_MONITORING', None))


def reading_to_dict(r: VitalReading) -> dict:
    return {
        'id': r.pk,
        'timestamp': r.timestamp,
        'heart_rate': r.heart_rate,
        'oxygen_saturation': r.oxygen_saturation,
        'blood_pressure_systolic': r.blood_pressure_systolic,
        'blood_pressure_diastolic': r.blood_pressure_diastolic,
        'temperature': float(r.temperature) if r.temperature is not None else None,
        'source': r.source,
    }


def _history_for(patient, latest, cfg):
    if latest is None:
        return []
    start = latest.timestamp - timedelta(minutes=cfg['TREND_WINDOW_MINUTES'])
    qs = VitalReading.objects.filter(patient=patient, timestamp__gte=start,
                                     timestamp__lte=latest.timestamp).order_by('timestamp')
    return [reading_to_dict(r) for r in qs[:500]]


def evaluate_patient(patient, now=None, cfg=None):
    """Read-only evaluation of a patient's current monitoring status."""
    cfg = cfg or get_config()
    now = now or timezone.now()
    latest = VitalReading.objects.filter(patient=patient).order_by('-timestamp', '-id').first()
    ev = engine.evaluate(reading_to_dict(latest) if latest else None,
                         _history_for(patient, latest, cfg), now, cfg)
    return ev, latest


class ObservationError(Exception):
    def __init__(self, errors):
        super().__init__('Invalid observation')
        self.errors = errors


class DuplicateObservation(Exception):
    """An identical manual observation for the same patient was saved moments ago (double submit)."""
    def __init__(self, existing):
        super().__init__('Duplicate observation')
        self.existing = existing


DUPLICATE_WINDOW_SECONDS = 15


def _apply_finding(patient, finding, observation, ev, now, existing):
    """Create, update or escalate the unresolved alert for one finding. Returns (alert, action)."""
    common = dict(
        kind=finding.kind, parameter=finding.parameter, measured_value=finding.value_display,
        threshold=finding.threshold, reason=finding.reason, observation=observation,
        observed_at=observation.timestamp, evaluated_at=ev.evaluated_at, condition_active=True,
    )
    legacy = dict(
        bp=(f"{observation.blood_pressure_systolic}/{observation.blood_pressure_diastolic}"
            if observation.blood_pressure_systolic and observation.blood_pressure_diastolic else ''),
        oxygen=observation.oxygen_saturation,
    )
    if existing is None:
        alert = Alert.objects.create(
            patient=patient, rule_key=finding.rule_key, severity=finding.severity,
            recovery_status=finding.severity, triggered_at=now, state=Alert.STATE_OPEN,
            **common, **legacy,
        )
        alert.log(AlertEvent.CREATED, finding.reason, observation=observation, at=now)
        return alert, 'created'

    alert = existing
    relapsed = not alert.condition_active  # an earlier reading was back within limits
    for k, v in {**common, **legacy}.items():
        setattr(alert, k, v)
    alert.occurrence_count += 1
    if engine.SEVERITY_RANK[finding.severity] > engine.SEVERITY_RANK[alert.severity]:
        # Escalation policy: raise severity, re-open and re-notify (new notification token).
        previous_state = alert.get_state_display()
        alert.severity = alert.recovery_status = finding.severity
        alert.state = Alert.STATE_OPEN
        alert.acknowledged_by = None
        alert.acknowledged_at = None
        alert.triggered_at = now
        alert.save()
        alert.log(AlertEvent.ESCALATED,
                  f"Escalated to {alert.get_severity_display()} (was {previous_state}): {finding.reason}",
                  observation=observation, at=now)
        return alert, 'escalated'
    if relapsed:
        # A breach after recovery is a new event, not a repeat: re-open and re-notify.
        previous_state = alert.get_state_display()
        alert.state = Alert.STATE_OPEN
        alert.acknowledged_by = None
        alert.acknowledged_at = None
        alert.triggered_at = now
        alert.save()
        alert.log(AlertEvent.REOPENED, f"Breach returned after recovery (was {previous_state}): {finding.reason}",
                  observation=observation, at=now)
        return alert, 'reopened'
    alert.save()
    note = finding.reason
    if finding.severity != alert.severity:
        note += f" (now {finding.severity}-level; alert keeps highest severity reached)"
    alert.log(AlertEvent.REPEATED, note, observation=observation, at=now)
    return alert, 'updated'


@transaction.atomic
def sync_alerts(patient, ev, observation, now=None):
    """Reconcile unresolved alerts for `patient` with a fresh evaluation of `observation`."""
    now = now or timezone.now()
    Patient.objects.select_for_update().filter(pk=patient.pk).first()  # serialise per patient
    open_alerts = {a.rule_key: a for a in Alert.objects.select_for_update()
                   .filter(patient=patient, state__in=Alert.UNRESOLVED_STATES).exclude(rule_key='')}
    results = []
    seen = set()
    for finding in ev.findings:
        seen.add(finding.rule_key)
        alert, action = _apply_finding(patient, finding, observation, ev, now, open_alerts.get(finding.rule_key))
        results.append((alert, action))

    # Rules that no longer fire on this observation: mark "condition cleared" (once).
    # Resolution stays a deliberate human action.
    for rule_key, alert in open_alerts.items():
        if rule_key in seen or not alert.condition_active:
            continue
        measured = ev.vitals.get(alert.parameter, {}).get('value')
        if measured is None:
            continue  # parameter not measured this time: unknown, not normal
        alert.condition_active = False
        alert.evaluated_at = ev.evaluated_at
        alert.save(update_fields=['condition_active', 'evaluated_at', 'updated_at'])
        spec = ev.vitals[alert.parameter]
        alert.log(AlertEvent.CLEARED,
                  f"Latest {spec['label']} {engine._fmt(measured, spec['unit'])} no longer meets this rule. "
                  f"Review and resolve if appropriate.", observation=observation, at=now)
        results.append((alert, 'cleared'))
    return results


@transaction.atomic
def record_observation(patient, data, user=None, source=VitalReading.SOURCE_MANUAL, now=None):
    """Validate, persist and evaluate one observation. Raises ObservationError on invalid input.

    Returns dict(observation=VitalReading, evaluation=Evaluation, alerts=[(Alert, action), ...]).
    """
    cfg = get_config()
    now = now or timezone.now()
    cleaned, errors = engine.validate_observation(data, now, cfg)
    if errors:
        raise ObservationError(errors)
    temp = cleaned.get('temperature')
    if source == VitalReading.SOURCE_MANUAL:
        Patient.objects.select_for_update().filter(pk=patient.pk).first()  # serialise concurrent submits
        dup = VitalReading.objects.filter(
            patient=patient, source=source,
            recorded_by=user if getattr(user, 'is_authenticated', False) else None,
            timestamp__gte=now - timedelta(seconds=DUPLICATE_WINDOW_SECONDS),
            heart_rate=cleaned.get('heart_rate'), oxygen_saturation=cleaned.get('oxygen_saturation'),
            blood_pressure_systolic=cleaned.get('blood_pressure_systolic'),
            blood_pressure_diastolic=cleaned.get('blood_pressure_diastolic'),
            temperature=Decimal(str(temp)) if temp is not None else None,
        ).order_by('-timestamp').first()
        if dup is not None:
            raise DuplicateObservation(dup)
    obs = VitalReading.objects.create(
        patient=patient,
        timestamp=cleaned['timestamp'],
        heart_rate=cleaned.get('heart_rate'),
        oxygen_saturation=cleaned.get('oxygen_saturation'),
        blood_pressure_systolic=cleaned.get('blood_pressure_systolic'),
        blood_pressure_diastolic=cleaned.get('blood_pressure_diastolic'),
        temperature=Decimal(str(temp)) if temp is not None else None,
        source=source,
        recorded_by=user if getattr(user, 'is_authenticated', False) else None,
    )
    ev, latest = evaluate_patient(patient, now=now, cfg=cfg)
    alerts = []
    # Only reconcile alerts when the new observation is the patient's newest reading;
    # a back-dated entry is stored and charted but does not overwrite the current state.
    if latest is not None and latest.pk == obs.pk:
        alerts = sync_alerts(patient, ev, obs, now=now)
    return {'observation': obs, 'evaluation': ev, 'alerts': alerts}


def alert_to_dict(a: Alert, request_user=None) -> dict:
    return {
        'id': a.pk,
        'token': a.notification_token,
        'patient_id': a.patient_id,
        'patient_name': f"{a.patient.first_name} {a.patient.last_name}",
        'patient_code': a.patient.patient_id,
        'room': a.patient.room_number or '',
        'severity': a.severity,
        'severity_label': a.get_severity_display(),
        'kind': a.kind,
        'rule_key': a.rule_key,
        'parameter': a.parameter,
        'measured_value': a.measured_value,
        'threshold': a.threshold,
        'reason': a.reason,
        'state': a.state,
        'state_label': a.get_state_display(),
        'condition_active': a.condition_active,
        'occurrence_count': a.occurrence_count,
        'observed_at': a.observed_at.isoformat() if a.observed_at else None,
        'triggered_at': a.triggered_at.isoformat() if a.triggered_at else None,
        'acknowledged_at': a.acknowledged_at.isoformat() if a.acknowledged_at else None,
        'acknowledged_by': (a.acknowledged_by.get_full_name() or a.acknowledged_by.username)
        if a.acknowledged_by else None,
        'resolved_at': a.resolved_at.isoformat() if a.resolved_at else None,
    }


def monitored_patients():
    """Patients currently admitted to the ICU (the monitored population)."""
    return Patient.objects.filter(is_admitted=True).order_by('room_number', 'last_name', 'id')


def patient_summary(patient, now=None, cfg=None):
    ev, latest = evaluate_patient(patient, now=now, cfg=cfg)
    unresolved = Alert.objects.filter(patient=patient, state__in=Alert.UNRESOLVED_STATES).exclude(rule_key='')
    return {
        'id': patient.pk,
        'name': f"{patient.first_name} {patient.last_name}",
        'code': patient.patient_id,
        'room': patient.room_number or '',
        'is_demo': patient.patient_id.startswith('DEMO-'),
        'evaluation': ev.as_dict(),
        'latest_reading_id': latest.pk if latest else None,
        'latest_source': latest.get_source_display() if latest else None,
        'open_alerts': unresolved.filter(state=Alert.STATE_OPEN).count(),
        'acknowledged_alerts': unresolved.filter(state=Alert.STATE_ACKNOWLEDGED).count(),
    }
