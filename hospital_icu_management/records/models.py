"""CarePulse centralized patient record hub.

Design rules (see docs/RECORD_HUB.md):
* The ORIGINAL uploaded file, the EXTRACTED text, the SUGGESTED fields and the HUMAN-CONFIRMED
  structured fields are stored separately and never overwrite each other.
* Suggested values are unverified until a clinician confirms them; confirmation never silently
  replaces existing patient data (appending to the patient record is an explicit, audited choice).
* Files live in a private storage location outside static/media URLs and are only served through
  an authenticated, role-checked view.
"""
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.utils import timezone

from patients.models import Patient


class PrivateDocumentStorage(FileSystemStorage):
    """File storage outside static/ and MEDIA_URL. It has no public URL (url() raises), so files
    can only be streamed by the authenticated document view. The root is read from settings on
    each access so tests can redirect it to a temporary folder."""

    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return str(settings.CAREPULSE_PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        import os
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise ValueError('Medical documents have no public URL; use the authenticated document view.')


def _private_storage():
    return PrivateDocumentStorage()


def _document_path(instance, filename):
    # Never reuse the client-supplied filename on disk (path traversal / executable names).
    ext = {'application/pdf': 'pdf', 'image/png': 'png', 'image/jpeg': 'jpg',
           'text/plain': 'txt'}.get(instance.content_type, 'bin')
    return f"documents/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.{ext}"


class MedicalDocument(models.Model):
    TYPE_CHOICES = [
        ('discharge_summary', 'Discharge summary'),
        ('prescription', 'Prescription'),
        ('lab_report', 'Laboratory report'),
        ('diagnostic_report', 'Diagnostic / imaging report'),
        ('referral', 'Referral letter'),
        ('clinical_note', 'Clinical note'),
        ('other', 'Other medical document'),
    ]
    SOURCE_CHOICES = [
        ('scan', 'Scanned paper record'),
        ('digital', 'Digital file'),
        ('external', 'External hospital / laboratory'),
        ('demo', 'Synthetic demonstration document'),
    ]
    EXTRACTION_CHOICES = [
        ('not_attempted', 'Not attempted'),
        ('text', 'Text read directly from file'),
        ('ocr', 'OCR text extracted'),
        ('ocr_low_quality', 'OCR low quality - manual review required'),
        ('no_text', 'No readable text found'),
        ('unavailable', 'OCR unavailable - manual entry'),
        ('failed', 'Extraction failed - manual entry'),
    ]
    REVIEW_PENDING, REVIEW_CONFIRMED, REVIEW_REJECTED = 'pending', 'confirmed', 'rejected'
    REVIEW_CHOICES = [
        (REVIEW_PENDING, 'Awaiting review'),
        (REVIEW_CONFIRMED, 'Confirmed by staff'),
        (REVIEW_REJECTED, 'Rejected'),
    ]

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name='documents')

    # 1) original file + metadata
    file = models.FileField(storage=_private_storage, upload_to=_document_path, max_length=255)
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=50)
    file_size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64, db_index=True)
    document_type = models.CharField(max_length=30, choices=TYPE_CHOICES, default='other')
    title = models.CharField(max_length=200, blank=True)
    document_date = models.DateField(null=True, blank=True, help_text='Date written on the document')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='scan')
    source_facility = models.CharField(max_length=150, blank=True, help_text='Issuing hospital / laboratory')
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name='uploaded_documents')
    uploaded_at = models.DateTimeField(default=timezone.now, db_index=True)
    is_demo = models.BooleanField(default=False)

    # 2) extracted text (machine output, never edited)
    extraction_status = models.CharField(max_length=20, choices=EXTRACTION_CHOICES, default='not_attempted')
    extraction_engine = models.CharField(max_length=50, blank=True)
    extraction_error = models.CharField(max_length=255, blank=True)
    extracted_text = models.TextField(blank=True)
    extracted_at = models.DateTimeField(null=True, blank=True)

    # 3) suggested fields (machine output, unverified)
    suggestions = models.JSONField(default=dict, blank=True)

    # 4) human-confirmed structured information
    review_status = models.CharField(max_length=20, choices=REVIEW_CHOICES, default=REVIEW_PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='reviewed_documents')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=255, blank=True)
    confirmed_summary = models.TextField(blank=True)
    confirmed_diagnoses = models.TextField(blank=True)
    confirmed_medications = models.TextField(blank=True)
    confirmed_allergies = models.TextField(blank=True)
    confirmed_lab_results = models.TextField(blank=True)

    class Meta:
        ordering = ['-uploaded_at', '-id']
        indexes = [models.Index(fields=['patient', 'review_status']), models.Index(fields=['patient', 'sha256'])]

    def __str__(self):
        return f"{self.get_document_type_display()} #{self.pk} - {self.patient.patient_id}"

    @property
    def display_title(self):
        return self.title or f"{self.get_document_type_display()} ({self.original_filename})"

    @property
    def is_image(self):
        return self.content_type.startswith('image/')


class AuditEntry(models.Model):
    """Who did what to which record, and when. Holds identifiers and action names only - never
    clinical content, passwords or secrets."""
    ACTIONS = [
        ('patient_viewed', 'Viewed patient record'),
        ('timeline_viewed', 'Viewed patient timeline'),
        ('document_uploaded', 'Uploaded document'),
        ('document_extracted', 'Text extraction ran'),
        ('document_viewed', 'Opened document file'),
        ('document_confirmed', 'Confirmed document'),
        ('document_rejected', 'Rejected document'),
        ('patient_record_appended', 'Appended confirmed data to patient record'),
        ('duplicate_flagged', 'Flagged possible duplicate'),
        ('duplicate_reviewed', 'Reviewed duplicate flag'),
        ('handover_prepared', 'Prepared shift handover'),
        ('handover_received', 'Received shift handover'),
    ]
    at = models.DateTimeField(default=timezone.now, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=40, choices=ACTIONS)
    patient = models.ForeignKey(Patient, on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_entries')
    document = models.ForeignKey(MedicalDocument, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='audit_entries')
    detail = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-at', '-id']

    def __str__(self):
        return f"{self.at:%Y-%m-%d %H:%M} {self.actor} {self.action}"

    @classmethod
    def record(cls, actor, action, patient=None, document=None, detail=''):
        return cls.objects.create(actor=actor if getattr(actor, 'is_authenticated', False) else None,
                                  action=action, patient=patient, document=document, detail=detail[:255])


class DuplicateFlag(models.Model):
    """A suspected duplicate patient record awaiting HUMAN review. Records are never merged
    automatically; confirming a duplicate only documents the finding."""
    STATUS_CHOICES = [
        ('open', 'Awaiting review'),
        ('not_duplicate', 'Reviewed - different patients'),
        ('confirmed', 'Reviewed - same patient (merge not performed)'),
    ]
    patient_a = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='+')
    patient_b = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='+')
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open', db_index=True)
    flagged_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    flagged_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['status', '-flagged_at']
        constraints = [models.UniqueConstraint(fields=['patient_a', 'patient_b'], name='unique_duplicate_pair')]

    def save(self, *args, **kwargs):
        if self.patient_a_id and self.patient_b_id and self.patient_a_id > self.patient_b_id:
            self.patient_a_id, self.patient_b_id = self.patient_b_id, self.patient_a_id
        super().save(*args, **kwargs)


class Handover(models.Model):
    """A shift handover: a snapshot of what the outgoing staff member reviewed, plus receipt by the
    incoming staff member. The snapshot stores record identifiers so it stays traceable."""
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    prepared_at = models.DateTimeField(default=timezone.now, db_index=True)
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    notes = models.TextField(blank=True)
    snapshot = models.JSONField(default=dict)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    received_at = models.DateTimeField(null=True, blank=True)
    receiver_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-prepared_at']

    def __str__(self):
        return f"Handover #{self.pk} {self.prepared_at:%Y-%m-%d %H:%M}"
