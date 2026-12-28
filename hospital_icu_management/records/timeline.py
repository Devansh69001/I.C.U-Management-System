"""Chronological patient timeline assembled from existing records.

Every event is derived from a stored row and keeps that row's own timestamp, its source and (where
recorded) the staff member responsible. No event is synthesised to fill gaps.
"""
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from django.urls import reverse
from django.utils import timezone

from alerts.models import AlertEvent
from doctor.models import Prescription, TreatmentPlan
from monitoring import engine, services as mon
from nurse.models import Admission, PatientObservation
from patients.models import VitalReading

from .models import MedicalDocument

CATEGORIES = {
    'observation': 'Vital observations',
    'abnormal': 'Abnormal measurements only',
    'alert': 'Alerts & staff responses',
    'document': 'Documents',
    'medication': 'Prescriptions & treatment plans',
    'admission': 'Admissions & discharges',
    'note': 'Nursing notes',
}

SOURCE_LABEL = {
    'unknown': 'Legacy record', 'manual': 'Manual entry', 'simulator': 'Simulated monitor',
    'demo_seed': 'Synthetic demo data',
}


@dataclass
class Event:
    at: datetime
    category: str
    kind: str
    title: str
    detail: str = ''
    source: str = ''
    actor: str = ''
    severity: str = ''  # '', 'warning', 'critical', 'normal'
    link: str = ''
    ref: str = ''
    extra: dict = field(default_factory=dict)


def _name(user):
    return (user.get_full_name() or user.username) if user else ''


def _day_start(d):
    return timezone.make_aware(datetime.combine(d, time(0, 0))) if d else None


def build(patient, since=None, categories=None, limit=400):
    cats = set(categories or CATEGORIES)
    cfg = mon.get_config()
    events = []

    if cats & {'observation', 'abnormal'}:
        qs = VitalReading.objects.filter(patient=patient).select_related('recorded_by').order_by('-timestamp', '-id')
        if since:
            qs = qs.filter(timestamp__gte=since)
        for r in qs[:limit]:
            findings = []
            worst = 'normal'
            for vital, short in (('heart_rate', 'HR'), ('oxygen_saturation', 'SpO2'), ('blood_pressure_systolic', 'SBP'),
                                 ('blood_pressure_diastolic', 'DBP'), ('temperature', 'Temp')):
                val = getattr(r, vital)
                if val is None:
                    continue
                sev, _, thr = engine.classify_value(vital, float(val) if vital == 'temperature' else int(val), cfg)
                if sev in ('warning', 'critical'):
                    findings.append(f"{short} {val} ({thr})")
                    if sev == 'critical' or worst == 'normal':
                        worst = sev
            if 'observation' not in cats and not findings:
                continue
            values = ' · '.join(x for x in [
                f"HR {r.heart_rate}" if r.heart_rate is not None else '',
                f"SpO2 {r.oxygen_saturation}%" if r.oxygen_saturation is not None else '',
                f"BP {r.blood_pressure_systolic}/{r.blood_pressure_diastolic}" if r.blood_pressure_systolic else '',
                f"T {r.temperature}°C" if r.temperature is not None else ''] if x)
            events.append(Event(
                at=r.timestamp, category='observation', kind='abnormal' if findings else 'observation',
                title='Abnormal observation' if findings else 'Observation recorded', detail=values,
                source=SOURCE_LABEL.get(r.source, r.source), actor=_name(r.recorded_by), severity=worst,
                link=reverse('patient_monitor', args=[patient.pk]), ref=f'reading #{r.pk}',
                extra={'findings': findings}))

    if 'alert' in cats:
        qs = (AlertEvent.objects.filter(alert__patient=patient).select_related('alert', 'actor')
              .order_by('-created_at'))
        if since:
            qs = qs.filter(created_at__gte=since)
        for e in qs[:limit]:
            a = e.alert
            events.append(Event(
                at=e.created_at, category='alert', kind=e.event_type,
                title=f"Alert {e.get_event_type_display().lower()} - {a.get_severity_display()}",
                detail=e.message, source='Monitoring engine' if not e.actor else 'Staff action',
                actor=_name(e.actor) or 'Monitoring engine',
                severity=a.severity if e.event_type in ('created', 'escalated', 'reopened', 'repeated') else '',
                link=reverse('alerts_list') + f'?state=all#alert-{a.pk}',
                ref=f'alert #{a.pk}' + (f' · reading #{e.observation_id}' if e.observation_id else '')))

    if 'document' in cats:
        qs = MedicalDocument.objects.filter(patient=patient).select_related('uploaded_by', 'reviewed_by')
        for d in qs:
            if not since or d.uploaded_at >= since:
                events.append(Event(
                    at=d.uploaded_at, category='document', kind='document_uploaded',
                    title=f"Document uploaded - {d.get_document_type_display()}",
                    detail=d.display_title + (f" (dated {d.document_date:%d %b %Y})" if d.document_date else ''),
                    source=d.get_source_display() + f" · extraction: {d.get_extraction_status_display()}",
                    actor=_name(d.uploaded_by), link=reverse('document_detail', args=[d.pk]), ref=f'document #{d.pk}'))
            if d.reviewed_at and (not since or d.reviewed_at >= since):
                events.append(Event(
                    at=d.reviewed_at, category='document', kind=f'document_{d.review_status}',
                    title=f"Document {d.get_review_status_display().lower()}", detail=d.display_title,
                    source='Human-confirmed' if d.review_status == 'confirmed' else 'Staff review',
                    actor=_name(d.reviewed_by), link=reverse('document_detail', args=[d.pk]), ref=f'document #{d.pk}'))

    if 'medication' in cats:
        for rx in Prescription.objects.filter(patient=patient).select_related('doctor__user'):
            if not since or rx.created_at >= since:
                events.append(Event(
                    at=rx.created_at, category='medication', kind='prescription',
                    title=f"Prescription - {rx.medicine_name}",
                    detail=f"{rx.dosage} · {rx.frequency} · {rx.get_route_display()} · priority {rx.priority}",
                    source='Prescription record', actor=_name(rx.doctor.user),
                    link=reverse('prescription_detail', args=[rx.pk]), ref=f'prescription #{rx.pk}'))
        for tp in TreatmentPlan.objects.filter(patient=patient).select_related('doctor__user'):
            if not since or tp.created_at >= since:
                events.append(Event(
                    at=tp.created_at, category='medication', kind='treatment_plan',
                    title=f"Treatment plan - {tp.treatment_type}",
                    detail=f"{tp.get_status_display()} · priority {tp.priority} · starts {tp.start_date:%d %b %Y}",
                    source='Treatment plan record', actor=_name(tp.doctor.user),
                    link=reverse('treatment_plan_detail', args=[tp.pk]), ref=f'treatment plan #{tp.pk}'))

    if 'admission' in cats:
        for ad in Admission.objects.filter(patient=patient).select_related('nurse__user'):
            if not since or ad.admission_date_time >= since:
                events.append(Event(
                    at=ad.admission_date_time, category='admission', kind='admission_record',
                    title=f"Admission recorded - {ad.get_admission_type_display()}",
                    detail=f"Room {ad.room_number} · bed {ad.bed_number} · {ad.chief_complaint[:120]}",
                    source='Admission record', actor=_name(ad.nurse.user),
                    link=reverse('nurse:admission_detail', args=[ad.pk]), ref=f'admission #{ad.pk}'))
        if patient.discharge_date and (not since or patient.discharge_date >= since):
            events.append(Event(at=patient.discharge_date, category='admission', kind='discharge',
                                title='Discharged from ICU', detail='Patient record discharge date',
                                source='Patient record', ref=f'patient #{patient.pk}'))
        if patient.admission_date and (not since or patient.admission_date >= since):
            events.append(Event(at=patient.admission_date, category='admission', kind='admitted',
                                title='Admitted (patient record)', detail=f"Room {patient.room_number or '-'}",
                                source='Patient record', ref=f'patient #{patient.pk}'))

    if 'note' in cats:
        for ob in PatientObservation.objects.filter(patient=patient).select_related('nurse__user'):
            if not since or ob.observation_date_time >= since:
                events.append(Event(
                    at=ob.observation_date_time, category='note', kind='nursing_note', title='Nursing note',
                    detail=(ob.notes or '')[:200] or f"BP {ob.bp or '-'} · HR {ob.heart_rate or '-'}",
                    source='Nursing record', actor=_name(ob.nurse.user),
                    link=reverse('nurse:treatment_history_detail', args=[ob.pk]), ref=f'note #{ob.pk}'))

    events.sort(key=lambda e: e.at, reverse=True)
    return events[:limit]
