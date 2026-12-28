from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import ADMIN, DOCTOR, NURSE, any_role, get_role, has_role, role_required
from alerts.models import Alert
from doctor.models import Prescription, TreatmentPlan
from monitoring import services as mon
from nurse.models import Admission
from patients.models import Patient, VitalReading

from . import services, timeline
from .files import UploadRejected
from .forms import DocumentReviewForm, DocumentUploadForm, RejectForm
from .models import AuditEntry, DuplicateFlag, MedicalDocument

TIMELINE_RANGES = {1: 'Last 24 hours', 3: 'Last 3 days', 7: 'Last 7 days', 30: 'Last 30 days', 0: 'All time'}


def can_confirm_documents(user):
    """Confirming clinical content (diagnoses, medications, allergies, results) is a clinical action."""
    return has_role(user, DOCTOR, NURSE) or (has_role(user) and user.is_superuser)


# ------------------------------------------------------------------------------- search
@any_role
def hub_search(request):
    q = request.GET.get('q', '').strip()
    admitted = request.GET.get('admitted') == '1'
    results = list(services.search_patients(q, admitted_only=admitted)) if q else []
    same_name = services.name_collisions(results)
    rows = []
    for p in results:
        dups = services.duplicate_candidates(p)
        rows.append({'p': p, 'same_name': p.pk in same_name, 'dups': dups,
                     'documents': p.documents.count(), 'pending': p.documents.filter(review_status='pending').count()})
    return render(request, 'records/search.html', {
        'q': q, 'admitted': admitted, 'rows': rows, 'too_short': bool(q) and len(q) < 2,
        'recent_documents': MedicalDocument.objects.select_related('patient', 'uploaded_by')[:6],
        'pending_count': MedicalDocument.objects.filter(review_status='pending').count(),
        'open_flags': DuplicateFlag.objects.filter(status='open').count(),
    })


# ------------------------------------------------------------------------------- profile
def _status_counts(qs):
    counts = {k: 0 for k, _ in MedicalDocument.REVIEW_CHOICES}
    counts.update(dict(qs.order_by().values_list('review_status').annotate(n=Count('id'))))
    return counts


def _value_or_not_documented(v):
    return (v or '').strip() or None


@any_role
def patient_record(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    AuditEntry.record(request.user, 'patient_viewed', patient=patient)
    ev, latest = mon.evaluate_patient(patient)
    docs = patient.documents.select_related('uploaded_by', 'reviewed_by')
    confirmed = docs.filter(review_status='confirmed')
    return render(request, 'records/patient_record.html', {
        'patient': patient,
        'evaluation': ev, 'latest': latest,
        'allergies': _value_or_not_documented(patient.allergies),
        'history': _value_or_not_documented(patient.medical_history),
        'medications': _value_or_not_documented(patient.current_medications),
        'documents': docs[:20], 'doc_counts': _status_counts(docs),
        'confirmed_diagnoses': [d for d in confirmed if d.confirmed_diagnoses.strip()],
        'confirmed_allergies': [d for d in confirmed if d.confirmed_allergies.strip()],
        'confirmed_labs': [d for d in confirmed if d.confirmed_lab_results.strip()],
        'prescriptions': Prescription.objects.filter(patient=patient).select_related('doctor__user')[:10],
        'plans': TreatmentPlan.objects.filter(patient=patient).select_related('doctor__user')[:10],
        'admissions': Admission.objects.filter(patient=patient).select_related('nurse__user')[:10],
        'active_alerts': sorted(Alert.objects.filter(patient=patient, state__in=Alert.UNRESOLVED_STATES)
                                .exclude(rule_key=''), key=lambda a: (a.severity != 'critical', -a.triggered_at.timestamp())),
        'events': timeline.build(patient, limit=12),
        'dups': services.duplicate_candidates(patient),
        'flags': DuplicateFlag.objects.filter(Q(patient_a=patient) | Q(patient_b=patient)).select_related('patient_a', 'patient_b'),
        'reading_count': VitalReading.objects.filter(patient=patient).count(),
    })


@any_role
def patient_timeline(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    try:
        days = int(request.GET.get('days', 3))
    except ValueError:
        days = 3
    days = days if days in TIMELINE_RANGES else 3
    cats = [c for c in request.GET.getlist('cat') if c in timeline.CATEGORIES] or None
    if cats and 'observation' in cats and 'abnormal' in cats:
        cats.remove('abnormal')
    since = timezone.now() - timedelta(days=days) if days else None
    events = timeline.build(patient, since=since, categories=cats, limit=500)
    AuditEntry.record(request.user, 'timeline_viewed', patient=patient)
    return render(request, 'records/timeline.html', {
        'patient': patient, 'events': events, 'days': days, 'ranges': TIMELINE_RANGES,
        'categories': timeline.CATEGORIES, 'selected': cats or [c for c in timeline.CATEGORIES if c != 'abnormal'],
        'truncated': len(events) >= 500,
    })


# ------------------------------------------------------------------------------- documents
@any_role
def document_upload(request):
    patient = None
    pid = request.GET.get('patient') or request.POST.get('patient')
    if pid:
        patient = get_object_or_404(Patient, pk=pid)
    q = request.GET.get('q', '').strip()
    candidates = list(services.search_patients(q)) if (q and not patient) else []
    form = DocumentUploadForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        if patient is None:
            messages.error(request, 'Select the patient first.')
        elif form.is_valid():
            cd = form.cleaned_data
            try:
                doc = services.create_document(
                    patient, cd['file'], request.user, document_type=cd['document_type'], title=cd['title'],
                    document_date=cd['document_date'], source=cd['source'], source_facility=cd['source_facility'])
            except UploadRejected as exc:
                form.add_error('file', str(exc))
            except services.DuplicateDocument as exc:
                messages.warning(request, f'This exact file was already uploaded for this patient as document #{exc.existing.pk}.')
                return redirect('document_detail', pk=exc.existing.pk)
            else:
                messages.success(request, f'Document #{doc.pk} stored. Text extraction: '
                                          f'{doc.get_extraction_status_display()}. Review it before it is used.')
                return redirect('document_detail', pk=doc.pk)
    return render(request, 'records/upload.html', {
        'form': form, 'patient': patient, 'q': q, 'candidates': candidates,
        'same_name': services.name_collisions(candidates),
        'dups': services.duplicate_candidates(patient) if patient else [],
    })


def _initial_from_suggestions(doc):
    s = doc.suggestions or {}
    init = {}
    dt = s.get('document_type') or {}
    if doc.document_type == 'other' and dt.get('value'):
        init['document_type'] = dt['value']
    dates = [d for d in s.get('dates', []) if not d.get('ambiguous')]
    if not doc.document_date and dates:
        init['document_date'] = dates[0]['iso']
    if s.get('diagnoses'):
        init['confirmed_diagnoses'] = '\n'.join(s['diagnoses'])
    if s.get('allergies'):
        init['confirmed_allergies'] = '\n'.join(s['allergies'])
    if s.get('medications'):
        init['confirmed_medications'] = '\n'.join(s['medications'])
    if s.get('lab_results'):
        init['confirmed_lab_results'] = '\n'.join(r['line'] for r in s['lab_results'])
    return init


@any_role
def document_detail(request, pk):
    doc = get_object_or_404(MedicalDocument.objects.select_related('patient', 'uploaded_by', 'reviewed_by'), pk=pk)
    can_confirm = can_confirm_documents(request.user)
    review_form, reject_form = None, RejectForm()
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'confirm':
            if not can_confirm:
                return render(request, '403.html', {'message': 'Only doctors and nurses can confirm clinical document content.'}, status=403)
            review_form = DocumentReviewForm(request.POST, instance=doc)
            if review_form.is_valid():
                changed = services.confirm_document(doc, request.user, review_form.cleaned_data,
                                                    append_allergies=review_form.cleaned_data['append_allergies'],
                                                    append_history=review_form.cleaned_data['append_history'])
                messages.success(request, f'Document #{doc.pk} confirmed.' + (
                    f" Appended to the patient record: {', '.join(changed)}." if changed else ''))
                return redirect('document_detail', pk=doc.pk)
        elif action == 'reject':
            reject_form = RejectForm(request.POST)
            if reject_form.is_valid():
                services.reject_document(doc, request.user, reject_form.cleaned_data['note'])
                messages.info(request, f'Document #{doc.pk} rejected; it stays on file but is excluded from the record summary.')
                return redirect('document_detail', pk=doc.pk)
        elif action == 'extract':
            services.run_document_extraction(doc, request.user, keep_user_type=True)
            messages.info(request, f'Text extraction re-run: {doc.get_extraction_status_display()}.')
            return redirect('document_detail', pk=doc.pk)
        else:
            messages.error(request, 'Unknown action.')
    if review_form is None:
        initial = _initial_from_suggestions(doc) if doc.review_status == 'pending' else {}
        review_form = DocumentReviewForm(instance=doc, initial=initial)
    return render(request, 'records/document_detail.html', {
        'doc': doc, 'review_form': review_form, 'reject_form': reject_form, 'can_confirm': can_confirm,
        's': doc.suggestions or {}, 'prefilled': doc.review_status == 'pending' and bool(_initial_from_suggestions(doc)),
        'audit': doc.audit_entries.select_related('actor')[:20],
    })


@any_role
def document_file(request, pk):
    """Stream the original file to an authorised user. Files have no public URL."""
    doc = get_object_or_404(MedicalDocument, pk=pk)
    try:
        fh = doc.file.open('rb')
    except (FileNotFoundError, ValueError):
        raise Http404('File missing from storage')
    AuditEntry.record(request.user, 'document_viewed', patient=doc.patient, document=doc)
    download = request.GET.get('download') == '1'
    resp = FileResponse(fh, content_type=doc.content_type, as_attachment=download,
                        filename=f"document-{doc.pk}.{doc.file.name.rsplit('.', 1)[-1]}")
    resp['X-Content-Type-Options'] = 'nosniff'
    # Images/text are fully sandboxed. PDFs keep a restrictive policy without 'sandbox', which would
    # stop the browser's built-in PDF viewer; their content was verified as real PDF at upload.
    resp['Content-Security-Policy'] = ("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
                                       + ('' if doc.content_type == 'application/pdf' else '; sandbox'))
    resp['Cache-Control'] = 'private, no-store'
    resp['X-Frame-Options'] = 'SAMEORIGIN'
    return resp


@any_role
def document_list(request):
    qs = MedicalDocument.objects.select_related('patient', 'uploaded_by', 'reviewed_by')
    q = request.GET.get('q', '').strip()
    dtype = request.GET.get('type', '')
    status = request.GET.get('status', '')
    extraction = request.GET.get('extraction', '')
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(extracted_text__icontains=q) | Q(confirmed_summary__icontains=q)
                       | Q(confirmed_diagnoses__icontains=q) | Q(confirmed_medications__icontains=q)
                       | Q(confirmed_lab_results__icontains=q) | Q(source_facility__icontains=q)
                       | Q(patient__patient_id__icontains=q) | Q(patient__first_name__icontains=q)
                       | Q(patient__last_name__icontains=q))
    if dtype in dict(MedicalDocument.TYPE_CHOICES):
        qs = qs.filter(document_type=dtype)
    if status in dict(MedicalDocument.REVIEW_CHOICES):
        qs = qs.filter(review_status=status)
    if extraction in dict(MedicalDocument.EXTRACTION_CHOICES):
        qs = qs.filter(extraction_status=extraction)
    return render(request, 'records/document_list.html', {
        'docs': qs[:200], 'q': q, 'dtype': dtype, 'status': status, 'extraction': extraction,
        'types': MedicalDocument.TYPE_CHOICES, 'statuses': MedicalDocument.REVIEW_CHOICES,
        'extractions': MedicalDocument.EXTRACTION_CHOICES,
        'counts': _status_counts(MedicalDocument.objects.all()),
    })


# ------------------------------------------------------------------------------- duplicates
@require_POST
@any_role
def flag_duplicate(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    other = get_object_or_404(Patient, pk=request.POST.get('other'))
    reason = request.POST.get('reason', '').strip() or 'Flagged manually by staff'
    try:
        flag, created = services.flag_duplicate(patient, other, request.user, reason)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, 'Flagged for administrator review. Records were NOT merged.' if created
                         else 'This pair is already flagged for review.')
    return redirect('patient_record', pk=pk)


@role_required(ADMIN)
def duplicates_review(request):
    if request.method == 'POST':
        flag = get_object_or_404(DuplicateFlag, pk=request.POST.get('flag'))
        status = request.POST.get('status')
        if status not in ('not_duplicate', 'confirmed'):
            messages.error(request, 'Choose a review outcome.')
        else:
            services.review_duplicate(flag, request.user, status, request.POST.get('note', ''))
            messages.success(request, f'Duplicate flag #{flag.pk} reviewed. No records were merged or deleted.')
        return redirect('duplicates_review')
    return render(request, 'records/duplicates.html', {
        'flags': DuplicateFlag.objects.select_related('patient_a', 'patient_b', 'flagged_by', 'reviewed_by'),
    })


@role_required(ADMIN)
def record_audit(request):
    qs = AuditEntry.objects.select_related('actor', 'patient', 'document')
    action = request.GET.get('action', '')
    if action in dict(AuditEntry.ACTIONS):
        qs = qs.filter(action=action)
    return render(request, 'records/record_audit.html', {
        'entries': qs[:300], 'action': action, 'actions': AuditEntry.ACTIONS})
