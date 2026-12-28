"""Role-specific home dashboards (administrator / doctor / nurse), patient discharge and the
alert audit log. Every number shown is computed from the database at request time; metrics the
data model cannot support are reported as "not available" instead of being estimated.
"""
from datetime import timedelta
from statistics import median

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import (ADMIN, DOCTOR, NURSE, ROLE_LABELS, any_role, can_discharge,
                                  can_manage_alerts, can_record_observations, get_role, get_staff,
                                  role_required)
from alerts.models import Alert, AlertEvent
from doctor.models import Prescription, TreatmentPlan
from equipment.models import Equipment
from nurse.models import Admission
from patients.models import Patient, VitalReading
from staff.models import Staff

from .views import _dashboard_data


def _records_context():
    from records.models import Handover, MedicalDocument
    return {
        'pending_docs': MedicalDocument.objects.filter(review_status='pending').select_related('patient', 'uploaded_by')[:6],
        'pending_docs_count': MedicalDocument.objects.filter(review_status='pending').count(),
        'latest_handover': Handover.objects.select_related('prepared_by', 'received_by').first(),
    }

RANGE_CHOICES = {1: 'Last 24 hours', 7: 'Last 7 days', 30: 'Last 30 days'}


def _range_days(request, default=7):
    try:
        days = int(request.GET.get('days', default))
    except (TypeError, ValueError):
        days = default
    return days if days in RANGE_CHOICES else default


def _fmt_minutes(values):
    if not values:
        return None
    m = median(values)
    if m < 1:
        return f"{m * 60:.0f} s"
    if m < 120:
        return f"{m:.0f} min"
    return f"{m / 60:.1f} h"


def bed_capacity():
    """Configured ICU bed capacity (settings/env ICU_BED_CAPACITY) or None when not configured."""
    try:
        cap = int(getattr(settings, 'ICU_BED_CAPACITY', None) or 0)
    except (TypeError, ValueError):
        return None
    return cap if cap > 0 else None


def admin_metrics(days, now=None):
    now = now or timezone.now()
    since = now - timedelta(days=days)
    engine_alerts = Alert.objects.exclude(rule_key='')
    unresolved = engine_alerts.filter(state__in=Alert.UNRESOLVED_STATES)
    admitted = Patient.objects.filter(is_admitted=True)
    n_admitted = admitted.count()
    cap = bed_capacity()

    acked = engine_alerts.filter(acknowledged_at__gte=since, triggered_at__isnull=False)
    ack_minutes = [max(0.0, (a.acknowledged_at - a.triggered_at).total_seconds() / 60)
                   for a in acked.only('acknowledged_at', 'triggered_at')]
    resolved = engine_alerts.filter(resolved_at__gte=since, triggered_at__isnull=False)
    res_minutes = [max(0.0, (a.resolved_at - a.triggered_at).total_seconds() / 60)
                   for a in resolved.only('resolved_at', 'triggered_at')]

    equipment = list(Equipment.objects.values('status').annotate(n=Count('id')).order_by('status'))
    status_labels = dict(Equipment.STATUS_CHOICES)
    soon = now.date() + timedelta(days=7)

    obs = VitalReading.objects.filter(timestamp__gte=since)
    notes = []
    if cap is None:
        notes.append('Bed capacity is not configured, so occupancy % and free beds are not shown. '
                     'Set ICU_BED_CAPACITY in .env to enable them.')
    if not Admission.objects.exists():
        notes.append('No admission records exist yet.')
    return {
        'days': days,
        'range_label': RANGE_CHOICES[days],
        'admitted': n_admitted,
        'total_patients': Patient.objects.count(),
        'capacity': cap,
        'free_beds': (cap - n_admitted) if cap is not None else None,
        'occupancy_pct': round(100 * n_admitted / cap) if cap else None,
        'alerts': {
            'unresolved': unresolved.count(),
            'critical': unresolved.filter(severity='critical').count(),
            'warning': unresolved.filter(severity='warning').count(),
            'open': unresolved.filter(state=Alert.STATE_OPEN).count(),
            'acknowledged': unresolved.filter(state=Alert.STATE_ACKNOWLEDGED).count(),
            'raised_in_range': engine_alerts.filter(triggered_at__gte=since).count(),
            'acknowledged_in_range': len(ack_minutes),
            'resolved_in_range': len(res_minutes),
            'median_ack': _fmt_minutes(ack_minutes),
            'median_resolve': _fmt_minutes(res_minutes),
        },
        'admissions_in_range': Patient.objects.filter(admission_date__gte=since).count(),
        'discharges_in_range': Patient.objects.filter(discharge_date__gte=since).count(),
        'recent_admissions': Patient.objects.filter(admission_date__isnull=False).order_by('-admission_date')[:6],
        'recent_discharges': Patient.objects.filter(discharge_date__isnull=False).order_by('-discharge_date')[:6],
        'equipment': [{'status': e['status'], 'label': status_labels.get(e['status'], e['status']), 'n': e['n']}
                      for e in equipment],
        'equipment_total': sum(e['n'] for e in equipment),
        'maintenance_due': Equipment.objects.filter(next_maintenance_date__isnull=False,
                                                    next_maintenance_date__lte=soon)
                                            .exclude(status='out of service').order_by('next_maintenance_date')[:5],
        'staff': {r['role']: r['n'] for r in Staff.objects.filter(availability_status=True, user__is_active=True)
                  .values('role').annotate(n=Count('id'))},
        'pending_accounts': Staff.objects.filter(user__is_active=False).count(),
        'observations_in_range': obs.count(),
        'observations_by_source': {VitalReading(source=r['source']).get_source_display(): r['n']
                                   for r in obs.values('source').annotate(n=Count('id')).order_by('-n')},
        'recent_events': AlertEvent.objects.select_related('alert__patient', 'actor').order_by('-created_at')[:8],
        'notes': notes,
        'records': _records_metrics(since),
        'response': _response_metrics(days),
    }


def _records_metrics(since):
    from records.models import DuplicateFlag, Handover, MedicalDocument
    docs = MedicalDocument.objects.all()
    return {
        'total': docs.count(),
        'uploaded_in_range': docs.filter(uploaded_at__gte=since).count(),
        'pending': docs.filter(review_status='pending').count(),
        'confirmed': docs.filter(review_status='confirmed').count(),
        'rejected': docs.filter(review_status='rejected').count(),
        'needs_manual': docs.filter(extraction_status__in=['ocr_low_quality', 'no_text', 'unavailable', 'failed']).count(),
        'ocr_ok': docs.filter(extraction_status__in=['ocr', 'text']).count(),
        'open_flags': DuplicateFlag.objects.filter(status='open').count(),
        'handovers_in_range': Handover.objects.filter(prepared_at__gte=since).count(),
        'handovers_unreceived': Handover.objects.filter(received_at__isnull=True).count(),
    }


def _response_metrics(days):
    from .response import summary
    r = summary(days=days)
    return {'median_ack': r['median_ack'], 'within_ack_pct': r['within_ack_pct'], 'measured_ack': r['measured_ack'],
            'overdue': len(r['overdue']), 'unacknowledged': len(r['unacknowledged']), 'targets': r['targets']}


@any_role
def home(request):
    role = get_role(request.user)
    if role == ADMIN:
        return admin_dashboard(request)
    if role == DOCTOR:
        return doctor_dashboard(request)
    return nurse_dashboard(request)


@role_required(ADMIN)
def admin_dashboard(request):
    days = _range_days(request)
    return render(request, 'monitoring/home_admin.html', {
        'm': admin_metrics(days), 'ranges': RANGE_CHOICES, 'initial': _dashboard_data(),
        'role_label': ROLE_LABELS[ADMIN], 'today': timezone.localdate(),
    })


def _clinical_context(request):
    data = _dashboard_data()
    review = []
    for p in data['patients']:
        ev = p['evaluation']
        for f in ev['findings']:
            review.append({'patient': p, 'finding': f, 'latest_at': ev['latest_at'], 'stale': ev['is_stale']})
    review.sort(key=lambda r: (r['finding']['severity'] != 'critical', r['patient']['name']))
    due = [p for p in data['patients'] if p['evaluation']['status'] in ('stale', 'no_data')]
    return data, review, due


@role_required(DOCTOR)
def doctor_dashboard(request):
    data, review, due = _clinical_context(request)
    staff = get_staff(request.user)
    return render(request, 'monitoring/home_doctor.html', {
        'initial': data, 'review': review, 'due': due,
        'my_prescriptions': Prescription.objects.filter(doctor=staff).select_related('patient')[:5],
        'my_plans': TreatmentPlan.objects.filter(doctor=staff, status='active').select_related('patient')[:5],
        'can_manage': can_manage_alerts(request.user), 'role_label': ROLE_LABELS[DOCTOR],
        **_records_context(),
    })


@role_required(NURSE)
def nurse_dashboard(request):
    data, review, due = _clinical_context(request)
    return render(request, 'monitoring/home_nurse.html', {
        'initial': data, 'review': review, 'due': due,
        'my_observations': VitalReading.objects.filter(recorded_by=request.user)
                                               .select_related('patient').order_by('-timestamp')[:8],
        'can_manage': can_manage_alerts(request.user), 'can_record': can_record_observations(request.user),
        'role_label': ROLE_LABELS[NURSE],
        **_records_context(),
    })


@require_POST
@any_role
def discharge_patient(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    if not can_discharge(request.user):
        messages.error(request, 'You are not permitted to discharge patients.')
        return redirect('patient_monitor', pk=pk)
    if not patient.is_admitted:
        messages.info(request, f'{patient.first_name} {patient.last_name} is not currently admitted.')
        return redirect('patient_monitor', pk=pk)
    with transaction.atomic():
        patient.is_admitted = False
        patient.discharge_date = timezone.now()
        patient.save(update_fields=['is_admitted', 'discharge_date', 'updated_at'])
        open_alerts = Alert.objects.filter(patient=patient, state__in=Alert.UNRESOLVED_STATES)
        n = 0
        for alert in open_alerts:
            n += alert.resolve(request.user, 'Patient discharged from ICU')
    messages.success(request, f'{patient.first_name} {patient.last_name} discharged from the ICU.'
                              + (f' {n} unresolved alert(s) closed with note "Patient discharged".' if n else ''))
    return redirect('patient_monitor', pk=pk)


@role_required(ADMIN)
def audit_log(request):
    days = _range_days(request, default=7)
    etype = request.GET.get('type', '')
    since = timezone.now() - timedelta(days=days)
    qs = (AlertEvent.objects.filter(created_at__gte=since)
          .select_related('alert__patient', 'actor').order_by('-created_at'))
    if etype in dict(AlertEvent.EVENT_CHOICES):
        qs = qs.filter(event_type=etype)
    counts = {r['event_type']: r['n'] for r in AlertEvent.objects.filter(created_at__gte=since)
              .values('event_type').annotate(n=Count('id'))}
    return render(request, 'monitoring/audit_log.html', {
        'events': qs[:300], 'days': days, 'ranges': RANGE_CHOICES, 'etype': etype,
        'types': AlertEvent.EVENT_CHOICES, 'counts': counts, 'total': sum(counts.values()),
    })


@role_required(ADMIN)
@require_POST
def approve_account(request, staff_pk):
    staff = get_object_or_404(Staff.objects.select_related('user'), pk=staff_pk)
    if staff.user.is_active:
        messages.info(request, f'{staff.user.username} is already active.')
    else:
        staff.user.is_active = True
        staff.user.save(update_fields=['is_active'])
        messages.success(request, f'Account {staff.user.username} ({staff.get_role_display()}) approved.')
    return redirect('staff_list')
