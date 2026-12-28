"""Record-hub services: document intake, review, patient search and duplicate detection."""
import re
from datetime import date, datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from patients.models import Patient

from . import extraction, suggest
from .files import UploadRejected, validate_upload
from .models import AuditEntry, DuplicateFlag, MedicalDocument

PLACEHOLDER_PHONES = {'', '0000000000', '9999999999', '1234567890'}


class DuplicateDocument(Exception):
    def __init__(self, existing):
        super().__init__('Duplicate document')
        self.existing = existing


@transaction.atomic
def create_document(patient, uploaded, user, *, document_type='', title='', document_date=None,
                    source='scan', source_facility='', is_demo=False, run_extraction=True):
    """Validate, store and (optionally) extract text from an upload. Raises UploadRejected / DuplicateDocument."""
    content_type, sha, size = validate_upload(uploaded)
    existing = MedicalDocument.objects.filter(patient=patient, sha256=sha).exclude(review_status='rejected').first()
    if existing:
        raise DuplicateDocument(existing)
    doc = MedicalDocument(
        patient=patient, original_filename=(uploaded.name or 'document')[:255], content_type=content_type,
        file_size=size, sha256=sha, document_type=document_type or 'other', title=title[:200],
        document_date=document_date, source=source, source_facility=source_facility[:150],
        uploaded_by=user if getattr(user, 'is_authenticated', False) else None, is_demo=is_demo)
    doc.file.save('upload', uploaded, save=False)
    doc.save()
    AuditEntry.record(user, 'document_uploaded', patient=patient, document=doc,
                      detail=f'{doc.get_document_type_display()} · {content_type} · {size} bytes')
    if run_extraction:
        run_document_extraction(doc, user, keep_user_type=bool(document_type))
    return doc


def run_document_extraction(doc, user=None, keep_user_type=True):
    result = extraction.extract_text(doc.file.path, doc.content_type)
    doc.extraction_status = result.status
    doc.extraction_engine = result.engine
    doc.extraction_error = result.error[:255]
    doc.extracted_text = result.text
    doc.extracted_at = timezone.now()
    known_ids = list(Patient.objects.exclude(pk=doc.patient_id).values_list('patient_id', flat=True)[:20000])
    doc.suggestions = suggest.suggest(result.text, doc.patient, known_ids) if result.text.strip() else {'unverified': True}
    doc.suggestions['quality'] = result.quality
    if not keep_user_type and doc.suggestions.get('document_type', {}).get('confidence') in ('keyword match',):
        doc.document_type = doc.suggestions['document_type']['value']
    doc.save()
    AuditEntry.record(user, 'document_extracted', patient=doc.patient, document=doc,
                      detail=f'{result.status} via {result.engine or "none"}')
    return result


def _append(existing, addition, label):
    addition = addition.strip()
    if not addition:
        return existing
    block = f"[{label}] {addition}"
    return f"{existing.rstrip()}\n{block}" if (existing or '').strip() else block


@transaction.atomic
def confirm_document(doc, user, data, *, append_allergies=False, append_history=False):
    """Store HUMAN-CONFIRMED structured fields. Optionally append (never replace) confirmed allergies /
    diagnoses to the patient's master record, with a source label."""
    for f in ('document_type', 'title', 'document_date', 'source_facility', 'confirmed_summary',
              'confirmed_diagnoses', 'confirmed_medications', 'confirmed_allergies', 'confirmed_lab_results'):
        setattr(doc, f, data.get(f, getattr(doc, f)))
    doc.review_status = MedicalDocument.REVIEW_CONFIRMED
    doc.reviewed_by = user
    doc.reviewed_at = timezone.now()
    doc.review_note = (data.get('review_note') or '')[:255]
    doc.save()
    AuditEntry.record(user, 'document_confirmed', patient=doc.patient, document=doc)
    label = f"from document #{doc.pk}, confirmed by {user.get_full_name() or user.username} {timezone.localdate():%d %b %Y}"
    patient = doc.patient
    changed = []
    if append_allergies and doc.confirmed_allergies.strip():
        patient.allergies = _append(patient.allergies or '', doc.confirmed_allergies, label)
        changed.append('allergies')
    if append_history and doc.confirmed_diagnoses.strip():
        patient.medical_history = _append(patient.medical_history or '', 'Diagnosis: ' + doc.confirmed_diagnoses, label)
        changed.append('medical_history')
    if changed:
        patient.save(update_fields=changed + ['updated_at'])
        AuditEntry.record(user, 'patient_record_appended', patient=patient, document=doc,
                          detail='appended: ' + ', '.join(changed))
    return changed


def reject_document(doc, user, note):
    doc.review_status = MedicalDocument.REVIEW_REJECTED
    doc.reviewed_by = user
    doc.reviewed_at = timezone.now()
    doc.review_note = (note or '')[:255]
    doc.save(update_fields=['review_status', 'reviewed_by', 'reviewed_at', 'review_note'])
    AuditEntry.record(user, 'document_rejected', patient=doc.patient, document=doc)


# ---------------------------------------------------------------------------------- search
def _digits(s):
    return re.sub(r'\D', '', s or '')


def _parse_date(q):
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y'):
        try:
            return datetime.strptime(q, fmt).date()
        except ValueError:
            continue
    return None


def search_patients(query, admitted_only=False, limit=50):
    """Server-side patient search by internal patient ID, name tokens, phone or date of birth."""
    q = (query or '').strip()
    if len(q) < 2:
        return Patient.objects.none()
    qs = Patient.objects.all()
    dob = _parse_date(q)
    digits = _digits(q)
    if dob:
        qs = qs.filter(date_of_birth=dob)
    elif digits and len(digits) >= 6 and len(digits) == len(re.sub(r'[\s+()-]', '', q)):
        qs = qs.filter(Q(phone__icontains=digits) | Q(emergency_contact_phone__icontains=digits)
                       | Q(patient_id__icontains=q))
    else:
        cond = Q(patient_id__iexact=q) | Q(patient_id__icontains=q)
        tokens = [t for t in re.split(r'\s+', q) if t]
        name_q = Q()
        for t in tokens:
            name_q &= (Q(first_name__icontains=t) | Q(last_name__icontains=t))
        qs = qs.filter(cond | name_q)
    if admitted_only:
        qs = qs.filter(is_admitted=True)
    return qs.order_by('last_name', 'first_name', 'id')[:limit]


def duplicate_candidates(patient):
    """Other patients that MAY be the same person. Signals: same name + same date of birth, or the same
    real (non-placeholder) phone number. Returns [(other, reason)]. Never merges anything."""
    found = {}
    same_name_dob = Patient.objects.exclude(pk=patient.pk).filter(
        first_name__iexact=patient.first_name.strip(), last_name__iexact=patient.last_name.strip(),
        date_of_birth=patient.date_of_birth)
    for p in same_name_dob:
        found[p.pk] = (p, 'Same name and date of birth')
    phone = _digits(patient.phone)
    if phone not in PLACEHOLDER_PHONES and len(phone) >= 8:
        for p in Patient.objects.exclude(pk=patient.pk).filter(phone__icontains=phone[-8:]):
            if p.pk in found:
                found[p.pk] = (p, found[p.pk][1] + ' + same phone number')
            else:
                found[p.pk] = (p, 'Same phone number')
    return list(found.values())


def name_collisions(patients):
    """Within a result list, group patients that share a full name (shown with a 'same name' warning)."""
    counts = {}
    for p in patients:
        key = (p.first_name.strip().lower(), p.last_name.strip().lower())
        counts[key] = counts.get(key, 0) + 1
    return {p.pk for p in patients if counts[(p.first_name.strip().lower(), p.last_name.strip().lower())] > 1}


def flag_duplicate(patient, other, user, reason):
    if patient.pk == other.pk:
        raise ValueError('A patient cannot be flagged as a duplicate of itself.')
    a, b = sorted([patient.pk, other.pk])
    flag, created = DuplicateFlag.objects.get_or_create(
        patient_a_id=a, patient_b_id=b, defaults={'reason': reason[:255], 'flagged_by': user})
    if created:
        AuditEntry.record(user, 'duplicate_flagged', patient=patient, detail=f'possible duplicate of patient #{other.pk}')
    return flag, created


def review_duplicate(flag, user, status, note):
    flag.status = status
    flag.reviewed_by = user
    flag.reviewed_at = timezone.now()
    flag.review_note = (note or '')[:255]
    flag.save()
    AuditEntry.record(user, 'duplicate_reviewed', patient=flag.patient_a,
                      detail=f'patients #{flag.patient_a_id}/#{flag.patient_b_id}: {status}')
