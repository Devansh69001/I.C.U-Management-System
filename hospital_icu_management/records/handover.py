"""Structured shift handover.

The summary is assembled ONLY from stored records (alerts, alert events, observations, documents,
prescriptions, treatment plans, nursing notes, admissions/discharges). It contains no generated
diagnoses or recommendations. Preparing a handover freezes a snapshot of record identifiers and
displayed values; a different clinician then records receipt. Both steps are audited.
"""
from datetime import timedelta

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import DOCTOR, NURSE, any_role, has_role
from alerts.models import Alert, AlertEvent
from doctor.models import Prescription, TreatmentPlan
from monitoring import engine, services as mon
from nurse.models import Admission, PatientObservation
from patients.models import Patient, VitalReading

from .models import AuditEntry, Handover, MedicalDocument

PERIODS = {8: '8 hours', 12: '12 hours', 24: '24 hours'}


def can_handover(user):
    return has_role(user, DOCTOR, NURSE) or (has_role(user) and user.is_superuser)


def _name(u):
    return (u.get_full_name() or u.username) if u else 'Monitoring engine'


def _iso(dt):
    return dt.isoformat() if dt else None


def build_summary(hours, now=None):
    now = now or timezone.now()
    start = now - timedelta(hours=hours)
    cfg = mon.get_config()
    admitted = list(mon.monitored_patients())

    patients = []
    for p in admitted:
        ev, latest = mon.evaluate_patient(p, now=now, cfg=cfg)
        patients.append({
            'id': p.pk, 'name': f'{p.first_name} {p.last_name}', 'code': p.patient_id, 'room': p.room_number or '',
            'status': ev.status, 'latest_at': _iso(ev.latest_at), 'reading_id': latest.pk if latest else None,
            'vitals': {k: v['value'] for k, v in ev.vitals.items()},
            'explanation': ev.explanation[:3],
        })
    rank = {'critical': 0, 'warning': 1, 'stale': 2, 'no_data': 3, 'stable': 4}
    patients.sort(key=lambda x: (rank.get(x['status'], 9), x['room']))

    active = []
    for a in (Alert.objects.filter(state__in=Alert.UNRESOLVED_STATES).exclude(rule_key='')
              .select_related('patient', 'acknowledged_by')):
        active.append({'id': a.pk, 'patient_id': a.patient_id, 'patient': f'{a.patient.first_name} {a.patient.last_name}',
                       'severity': a.severity, 'state': a.state, 'reason': a.reason, 'triggered_at': _iso(a.triggered_at),
                       'acknowledged_by': _name(a.acknowledged_by) if a.acknowledged_by else None})
    active.sort(key=lambda x: (x['severity'] != 'critical', x['state'] != 'open'))

    abnormal = []
    for r in (VitalReading.objects.filter(patient__in=admitted, timestamp__gte=start, timestamp__lte=now)
              .select_related('patient').order_by('-timestamp')[:300]):
        findings = []
        for vital, short in (('heart_rate', 'HR'), ('oxygen_saturation', 'SpO2'), ('blood_pressure_systolic', 'SBP'),
                             ('blood_pressure_diastolic', 'DBP'), ('temperature', 'Temp')):
            val = getattr(r, vital)
            if val is not None:
                sev, _, thr = engine.classify_value(vital, float(val) if vital == 'temperature' else int(val), cfg)
                if sev in ('warning', 'critical'):
                    findings.append({'text': f'{short} {val} ({thr})', 'severity': sev})
        if findings:
            abnormal.append({'reading_id': r.pk, 'patient_id': r.patient_id,
                             'patient': f'{r.patient.first_name} {r.patient.last_name}', 'at': _iso(r.timestamp),
                             'findings': findings, 'source': r.get_source_display()})

    actions = []
    for e in (AlertEvent.objects.filter(created_at__gte=start, created_at__lte=now, actor__isnull=False)
              .select_related('alert__patient', 'actor')):
        actions.append({'at': _iso(e.created_at), 'what': f'Alert #{e.alert_id} {e.get_event_type_display().lower()}',
                        'patient': f'{e.alert.patient.first_name} {e.alert.patient.last_name}', 'by': _name(e.actor),
                        'ref': f'alert #{e.alert_id}'})
    for rx in Prescription.objects.filter(created_at__gte=start, created_at__lte=now).select_related('patient', 'doctor__user'):
        actions.append({'at': _iso(rx.created_at), 'what': f'Prescription: {rx.medicine_name} {rx.dosage}',
                        'patient': f'{rx.patient.first_name} {rx.patient.last_name}', 'by': _name(rx.doctor.user),
                        'ref': f'prescription #{rx.pk}'})
    for tp in TreatmentPlan.objects.filter(created_at__gte=start, created_at__lte=now).select_related('patient', 'doctor__user'):
        actions.append({'at': _iso(tp.created_at), 'what': f'Treatment plan: {tp.treatment_type}',
                        'patient': f'{tp.patient.first_name} {tp.patient.last_name}', 'by': _name(tp.doctor.user),
                        'ref': f'treatment plan #{tp.pk}'})
    for ob in PatientObservation.objects.filter(observation_date_time__gte=start, observation_date_time__lte=now).select_related('patient', 'nurse__user'):
        actions.append({'at': _iso(ob.observation_date_time), 'what': 'Nursing note recorded',
                        'patient': f'{ob.patient.first_name} {ob.patient.last_name}', 'by': _name(ob.nurse.user),
                        'ref': f'nursing note #{ob.pk}'})
    for d in MedicalDocument.objects.filter(reviewed_at__gte=start, reviewed_at__lte=now).select_related('patient', 'reviewed_by'):
        actions.append({'at': _iso(d.reviewed_at), 'what': f'Document #{d.pk} {d.get_review_status_display().lower()}',
                        'patient': f'{d.patient.first_name} {d.patient.last_name}', 'by': _name(d.reviewed_by),
                        'ref': f'document #{d.pk}'})
    for p in Patient.objects.filter(discharge_date__gte=start, discharge_date__lte=now):
        actions.append({'at': _iso(p.discharge_date), 'what': 'Discharged from ICU', 'patient': f'{p.first_name} {p.last_name}',
                        'by': '', 'ref': f'patient #{p.pk}'})
    for ad in Admission.objects.filter(admission_date_time__gte=start, admission_date_time__lte=now).select_related('patient', 'nurse__user'):
        actions.append({'at': _iso(ad.admission_date_time), 'what': f'Admission recorded ({ad.get_admission_type_display()})',
                        'patient': f'{ad.patient.first_name} {ad.patient.last_name}', 'by': _name(ad.nurse.user),
                        'ref': f'admission #{ad.pk}'})
    actions.sort(key=lambda x: x['at'], reverse=True)

    pending_docs = [{'id': d.pk, 'patient': f'{d.patient.first_name} {d.patient.last_name}', 'title': d.display_title}
                    for d in MedicalDocument.objects.filter(review_status='pending', patient__in=admitted).select_related('patient')]
    return {
        'period_start': _iso(start), 'period_end': _iso(now), 'hours': hours,
        'patients': patients, 'active_alerts': active, 'abnormal_readings': abnormal[:60],
        'stale_or_missing': [p for p in patients if p['status'] in ('stale', 'no_data')],
        'actions': actions[:80], 'pending_documents': pending_docs,
        'pending_alerts': [a for a in active if a['state'] == 'open'],
    }


@any_role
def handover_home(request):
    try:
        hours = int(request.GET.get('hours', request.POST.get('hours', 12)))
    except ValueError:
        hours = 12
    hours = hours if hours in PERIODS else 12
    if request.method == 'POST':
        if not can_handover(request.user):
            return render(request, '403.html', {'message': 'Only doctors and nurses can prepare a clinical handover.'}, status=403)
        summary = build_summary(hours)
        h = Handover.objects.create(prepared_by=request.user, period_start=summary['period_start'],
                                    period_end=summary['period_end'], notes=request.POST.get('notes', '')[:4000],
                                    snapshot=summary)
        AuditEntry.record(request.user, 'handover_prepared', detail=f'handover #{h.pk}')
        messages.success(request, f'Handover #{h.pk} prepared and signed. The incoming clinician should open it and confirm receipt.')
        return redirect('handover_detail', pk=h.pk)
    return render(request, 'records/handover_home.html', {
        's': build_summary(hours), 'hours': hours, 'periods': PERIODS, 'can_handover': can_handover(request.user),
        'recent': Handover.objects.select_related('prepared_by', 'received_by')[:10],
    })


@any_role
def handover_detail(request, pk):
    h = get_object_or_404(Handover.objects.select_related('prepared_by', 'received_by'), pk=pk)
    if request.method == 'POST':
        if not can_handover(request.user):
            return render(request, '403.html', {'message': 'Only doctors and nurses can receive a clinical handover.'}, status=403)
        if h.received_at:
            messages.info(request, 'This handover has already been received.')
        elif h.prepared_by_id == request.user.pk:
            messages.error(request, 'The incoming clinician must confirm receipt - not the person who prepared it.')
        else:
            h.received_by = request.user
            h.received_at = timezone.now()
            h.receiver_note = request.POST.get('note', '')[:255]
            h.save(update_fields=['received_by', 'received_at', 'receiver_note'])
            AuditEntry.record(request.user, 'handover_received', detail=f'handover #{h.pk}')
            messages.success(request, f'Receipt of handover #{h.pk} recorded.')
        return redirect('handover_detail', pk=pk)
    return render(request, 'records/handover_detail.html', {
        'h': h, 's': h.snapshot, 'can_receive': can_handover(request.user) and not h.received_at
        and h.prepared_by_id != request.user.pk})
