"""CarePulse record hub: upload validation, private storage, extraction/suggestions, review,
identity/duplicate handling, timeline, handover, response timing and permissions."""
import os
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from alerts.models import Alert
from doctor.models import Prescription
from monitoring import services as mon
from monitoring.response import alert_timing
from monitoring.tests.factories import add_reading, make_patient, make_user
from patients.models import Patient
from records import extraction, services, suggest
from records.files import UploadRejected, validate_upload
from records.handover import build_summary
from records.models import AuditEntry, DuplicateFlag, Handover, MedicalDocument
from records.timeline import build as build_timeline

DEMO_DIR = Path(__file__).resolve().parents[1] / 'demo_documents'
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64
PDF = b'%PDF-1.4\n%fake but correctly signed\n'


def upload(name, content, ctype='application/octet-stream'):
    return SimpleUploadedFile(name, content, content_type=ctype)


class TempStorageMixin:
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp(prefix='carepulse-test-')
        cls._override = override_settings(CAREPULSE_PRIVATE_MEDIA_ROOT=cls._tmp, CAREPULSE_OCR_ENABLED=False)
        cls._override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._override.disable()
        shutil.rmtree(cls._tmp, ignore_errors=True)


# ------------------------------------------------------------------------- validation
class UploadValidationTests(TestCase):
    def test_accepts_matching_types(self):
        for name, data, ct in (('a.png', PNG, 'image/png'), ('b.pdf', PDF, 'application/pdf'),
                               ('c.txt', 'Diagnosis: test\n'.encode(), 'text/plain'),
                               ('d.JPG', b'\xff\xd8\xff\xe0' + b'0' * 20, 'image/jpeg')):
            self.assertEqual(validate_upload(upload(name, data))[0], ct, name)

    def test_rejects_dangerous_or_mismatched_files(self):
        bad = [('virus.exe', b'MZ' + b'0' * 50), ('report.pdf', b'MZ' + b'0' * 50),  # exe renamed to pdf
               ('page.html', b'<html><script>x</script></html>'), ('image.svg', b'<svg onload=alert(1)>'),
               ('note.txt', b'<script>alert(1)</script>'), ('scan.png', PDF), ('empty.pdf', b''),
               ('bin.txt', b'abc\x00def'), ('archive.zip', b'PK\x03\x04')]
        for name, data in bad:
            with self.assertRaises(UploadRejected, msg=name):
                validate_upload(upload(name, data))

    @override_settings(CAREPULSE_MAX_UPLOAD_MB=1)
    def test_rejects_oversized_files(self):
        with self.assertRaises(UploadRejected):
            validate_upload(upload('big.pdf', PDF + b'0' * (1024 * 1024)))


# ------------------------------------------------------------------------- suggestions
class SuggestionTests(TestCase):
    def setUp(self):
        self.p = make_patient(patient_id='DEMO-ICU-002', first_name='Rohan', last_name='Demo')

    TEXT = ("RURAL DISTRICT HOSPITAL\nDISCHARGE SUMMARY\nPatient: Rohan Demo UHID: DEMO-ICU-002\n"
            "Date of discharge: 02/03/2026\nDiagnosis: Community-acquired pneumonia\nAllergies: Penicillin (rash)\n"
            "Course in hospital: improved\nDischarge medications:\nTab. Azithromycin 500 mg OD\nTab. Paracetamol 650 mg SOS\n\n"
            "Hemoglobin 11.2 g/dL\n")

    def test_extracts_literal_spans_only(self):
        s = suggest.suggest(self.TEXT, self.p)
        self.assertTrue(s['unverified'])
        self.assertEqual(s['document_type']['value'], 'discharge_summary')
        self.assertEqual(s['diagnoses'], ['Community-acquired pneumonia'])
        self.assertEqual(s['allergies'], ['Penicillin (rash)'])
        self.assertIn('Tab. Azithromycin 500 mg OD', s['medications'])
        self.assertEqual(s['lab_results'][0]['value'], '11.2')
        self.assertEqual(s['identity']['status'], 'match')

    def test_no_allergy_line_means_no_suggestion_not_negative(self):
        s = suggest.suggest('Prescription\nTab. Metformin 500 mg BD\n', self.p)
        self.assertEqual(s['allergies'], [])

    def test_identity_mismatch_and_name_only(self):
        self.assertEqual(suggest.identity_check('Patient ID: DEMO-ICU-003 Kavya', self.p)['status'], 'mismatch')
        self.assertEqual(suggest.identity_check('Patient: Rohan Demo', self.p)['status'], 'name_only')
        self.assertEqual(suggest.identity_check('nothing relevant', self.p)['status'], 'not_found')

    def test_mismatch_detected_when_ocr_garbles_the_label(self):
        # Regression: OCR read "Patient ID:" as "Patient D:" and the wrong-patient warning was missed.
        self.assertEqual(suggest.identity_check('Patient D: DEMO-ICU-003', self.p)['status'], 'mismatch')
        r = suggest.identity_check('LAB REPORT DEMO-ICU-003 Lactate 2.9', self.p, known_ids=['DEMO-ICU-003'])
        self.assertEqual((r['status'], r['other_ids']), ('mismatch', ['DEMO-ICU-003']))

    def test_ambiguous_dates_flagged(self):
        d = suggest.find_dates('Date 05/09/2026 and 25/09/2026')
        self.assertTrue(d[0]['ambiguous'])
        self.assertFalse(d[1]['ambiguous'])
        self.assertEqual(d[1]['iso'], '2026-09-25')


# ------------------------------------------------------------------------- intake workflow
class DocumentWorkflowTests(TempStorageMixin, TestCase):
    def setUp(self):
        self.nurse = make_user('rnurse', role='nurse')
        self.doctor = make_user('rdoc', role='doctor')
        self.admin = make_user('radmin', role='admin')
        self.nostaff = make_user('rnostaff')
        self.patient = make_patient(allergies='Sulfa (documented 2024)')

    def post_upload(self, f, **extra):
        data = {'patient': self.patient.pk, 'file': f, 'source': 'scan', 'confirm_identity': 'on', **extra}
        return self.client.post(reverse('document_upload') + f'?patient={self.patient.pk}', data)

    def test_upload_stores_privately_with_metadata_and_audit(self):
        self.client.force_login(self.nurse)
        r = self.post_upload(upload('scan.png', PNG))
        doc = MedicalDocument.objects.get()
        self.assertRedirects(r, reverse('document_detail', args=[doc.pk]), fetch_redirect_response=False)
        self.assertEqual((doc.uploaded_by, doc.content_type, doc.review_status), (self.nurse, 'image/png', 'pending'))
        self.assertEqual(doc.extraction_status, 'unavailable')  # OCR disabled in tests -> manual entry path
        path = Path(doc.file.path).resolve()
        self.assertTrue(str(path).startswith(str(Path(self._tmp).resolve())))
        self.assertFalse(str(path).startswith(str(Path(settings.MEDIA_ROOT).resolve())))
        self.assertNotIn('scan', path.name)  # client filename is never used on disk
        with self.assertRaises(ValueError):
            doc.file.url  # no public URL exists
        self.assertTrue(AuditEntry.objects.filter(action='document_uploaded', document=doc, actor=self.nurse).exists())

    def test_identity_confirmation_required_and_duplicate_file_detected(self):
        self.client.force_login(self.nurse)
        r = self.client.post(reverse('document_upload'), {'patient': self.patient.pk, 'file': upload('a.png', PNG), 'source': 'scan'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(MedicalDocument.objects.count(), 0)
        self.post_upload(upload('a.png', PNG))
        r = self.post_upload(upload('copy.png', PNG))
        self.assertEqual(MedicalDocument.objects.count(), 1)
        self.assertRedirects(r, reverse('document_detail', args=[MedicalDocument.objects.get().pk]), fetch_redirect_response=False)

    def test_rejected_upload_shows_error_and_stores_nothing(self):
        self.client.force_login(self.nurse)
        files_before = set(Path(self._tmp).rglob('*.*'))
        r = self.post_upload(upload('evil.pdf', b'MZ\x90\x00 not a pdf'))
        self.assertContains(r, 'does not match its extension')
        self.assertEqual(MedicalDocument.objects.count(), 0)
        self.assertEqual(set(Path(self._tmp).rglob('*.*')), files_before)  # nothing written to storage

    def test_file_endpoint_is_protected_and_safe(self):
        doc = services.create_document(self.patient, upload('x.txt', b'Diagnosis: test\n'), self.nurse)
        url = reverse('document_file', args=[doc.pk])
        self.assertEqual(self.client.get(url).status_code, 302)  # anonymous -> login
        self.client.force_login(self.nostaff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.doctor)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'text/plain')
        self.assertEqual(r['X-Content-Type-Options'], 'nosniff')
        self.assertIn('sandbox', r['Content-Security-Policy'])
        self.assertTrue(AuditEntry.objects.filter(action='document_viewed', actor=self.doctor).exists())
        self.assertEqual(self.client.get(reverse('document_file', args=[9999])).status_code, 404)

    def test_review_confirm_requires_clinician_and_check(self):
        doc = services.create_document(self.patient, upload('d.txt', b'Allergies: Latex\nDiagnosis: Asthma\n'), self.nurse)
        self.assertEqual(doc.extraction_status, 'text')
        url = reverse('document_detail', args=[doc.pk])
        data = {'action': 'confirm', 'document_type': 'clinical_note', 'confirmed_allergies': 'Latex',
                'confirmed_diagnoses': 'Asthma', 'append_allergies': 'on'}
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(url, {**data, 'checked_against_original': 'on'}).status_code, 403)
        self.client.force_login(self.doctor)
        self.client.post(url, data)  # missing "checked against original"
        doc.refresh_from_db()
        self.assertEqual(doc.review_status, 'pending')
        self.client.post(url, {**data, 'checked_against_original': 'on'})
        doc.refresh_from_db()
        self.assertEqual((doc.review_status, doc.reviewed_by), ('confirmed', self.doctor))
        self.patient.refresh_from_db()
        # appended, never replaced, and labelled with the source
        self.assertIn('Sulfa (documented 2024)', self.patient.allergies)
        self.assertIn('Latex', self.patient.allergies)
        self.assertIn(f'document #{doc.pk}', self.patient.allergies)
        self.assertTrue(AuditEntry.objects.filter(action='patient_record_appended', document=doc).exists())

    def test_confirmation_without_append_leaves_patient_record_untouched(self):
        doc = services.create_document(self.patient, upload('d.txt', b'Allergies: Latex\n'), self.nurse)
        services.confirm_document(doc, self.doctor, {'confirmed_allergies': 'Latex'})
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.allergies, 'Sulfa (documented 2024)')

    def test_admin_can_reject_and_rejected_content_is_excluded(self):
        doc = services.create_document(self.patient, upload('d.txt', b'Diagnosis: Wrong person\n'), self.nurse)
        self.client.force_login(self.admin)
        self.client.post(reverse('document_detail', args=[doc.pk]), {'action': 'reject', 'note': 'wrong patient'})
        doc.refresh_from_db()
        self.assertEqual(doc.review_status, 'rejected')
        r = self.client.get(reverse('patient_record', args=[self.patient.pk]))
        self.assertNotContains(r, 'Wrong person')

    def test_unconfirmed_suggestions_never_reach_the_record_summary(self):
        services.create_document(self.patient, upload('d.txt', b'Diagnosis: Suspected sepsis\nHemoglobin 9.1 g/dL\n'), self.nurse)
        self.client.force_login(self.doctor)
        r = self.client.get(reverse('patient_record', args=[self.patient.pk]))
        self.assertNotContains(r, 'Suspected sepsis')
        self.assertContains(r, 'Unconfirmed OCR values are never shown here')

    def test_patient_with_documents_cannot_be_deleted(self):
        services.create_document(self.patient, upload('d.txt', b'note\n'), self.nurse)
        self.client.force_login(self.admin)
        self.client.post(reverse('patient_delete', args=[self.patient.pk]))
        self.assertTrue(Patient.objects.filter(pk=self.patient.pk).exists())

    def test_document_search_by_extracted_text(self):
        services.create_document(self.patient, upload('d.txt', b'Tab. Amlodipine 5 mg OD\n'), self.nurse)
        self.client.force_login(self.nurse)
        r = self.client.get(reverse('document_list') + '?q=amlodipine')
        self.assertEqual(len(r.context['docs']), 1)
        r = self.client.get(reverse('document_list') + '?q=metformin')
        self.assertEqual(len(r.context['docs']), 0)


class ExtractionTests(TempStorageMixin, TestCase):
    def setUp(self):
        self.nurse = make_user('enurse', role='nurse')
        self.patient = make_patient(patient_id='DEMO-ICU-009')

    def _create(self, ocr_result):
        with override_settings(CAREPULSE_OCR_ENABLED=True), \
                mock.patch.object(extraction, 'ocr_available', return_value=True), \
                mock.patch.object(extraction, 'run_windows_ocr', return_value=ocr_result):
            return services.create_document(self.patient, upload('s.png', PNG), self.nurse)

    def test_ocr_success_low_quality_and_failure(self):
        good = self._create({'ok': True, 'language': 'en-US', 'page_count': 1, 'pages': [
            {'page': 1, 'text': 'LAB REPORT Patient ID: DEMO-ICU-009 Hemoglobin 11.2 g/dL reference range'}]})
        self.assertEqual(good.extraction_status, 'ocr')
        self.assertEqual(good.suggestions['identity']['status'], 'match')
        self.assertEqual(good.review_status, 'pending')  # OCR output is never auto-confirmed
        MedicalDocument.objects.all().delete()
        low = self._create({'ok': True, 'pages': [{'page': 1, 'text': '~~ |/ ;; ..'}]})
        self.assertEqual(low.extraction_status, 'ocr_low_quality')
        MedicalDocument.objects.all().delete()
        bad = self._create({'ok': False, 'error': 'engine missing'})
        self.assertEqual((bad.extraction_status, bad.extraction_error), ('failed', 'engine missing'))

    @skipUnless(extraction.SCRIPT.exists() and os.name == 'nt' and shutil.which('powershell'),
                'Windows OCR engine not available on this host')
    def test_real_windows_ocr_on_demo_scan(self):
        with override_settings(CAREPULSE_OCR_ENABLED=True), open(DEMO_DIR / 'rohan_previous_discharge_summary_scan.pdf', 'rb') as fh:
            doc = services.create_document(self.patient, upload('scan.pdf', fh.read()), self.nurse)
        self.assertIn(doc.extraction_status, ('ocr', 'ocr_low_quality'))
        self.assertIn('DISCHARGE SUMMARY', doc.extracted_text.upper())
        self.assertIn('Penicillin', ' '.join(doc.suggestions['allergies']))


# ------------------------------------------------------------------------- search & duplicates
class SearchAndDuplicateTests(TestCase):
    def setUp(self):
        self.nurse = make_user('snurse', role='nurse')
        self.admin = make_user('sadmin', role='admin')
        self.a = make_patient(patient_id='P-1001', first_name='Asha', last_name='Verma', date_of_birth=date(1980, 5, 1), phone='9812345678')
        self.b = make_patient(patient_id='P-2002', first_name='Asha', last_name='Verma', date_of_birth=date(1980, 5, 1), phone='0000000000')
        self.c = make_patient(patient_id='P-3003', first_name='Asha', last_name='Verma', date_of_birth=date(1991, 2, 2), phone='9000000001')

    def test_search_by_id_name_phone_dob(self):
        self.assertEqual(list(services.search_patients('P-2002')), [self.b])
        self.assertEqual(set(services.search_patients('asha verma')), {self.a, self.b, self.c})
        self.assertEqual(list(services.search_patients('9812345678')), [self.a])
        self.assertEqual(set(services.search_patients('01/05/1980')), {self.a, self.b})
        self.assertEqual(list(services.search_patients('a')), [])

    def test_same_name_is_flagged_and_duplicates_need_human_review(self):
        self.assertEqual([p for p, _ in services.duplicate_candidates(self.a)], [self.b])  # same name + DOB only
        self.client.force_login(self.nurse)
        r = self.client.get(reverse('records_search') + '?q=Asha Verma')
        self.assertEqual(len(r.context['rows']), 3)
        self.assertTrue(all(row['same_name'] for row in r.context['rows']))
        self.client.post(reverse('flag_duplicate', args=[self.a.pk]), {'other': self.b.pk, 'reason': 'Same name and DOB'})
        self.client.post(reverse('flag_duplicate', args=[self.b.pk]), {'other': self.a.pk})
        self.assertEqual(DuplicateFlag.objects.count(), 1)  # order-independent, idempotent
        flag = DuplicateFlag.objects.get()
        self.assertEqual(self.client.post(reverse('duplicates_review'), {'flag': flag.pk, 'status': 'confirmed'}).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(reverse('duplicates_review'), {'flag': flag.pk, 'status': 'confirmed', 'note': 'checked ID cards'})
        flag.refresh_from_db()
        self.assertEqual((flag.status, flag.reviewed_by), ('confirmed', self.admin))
        self.assertEqual(Patient.objects.filter(pk__in=[self.a.pk, self.b.pk]).count(), 2)  # never merged/deleted


# ------------------------------------------------------------------------- profile, timeline, handover
class ProfileTimelineHandoverTests(TempStorageMixin, TestCase):
    def setUp(self):
        self.nurse = make_user('tnurse', role='nurse')
        self.doctor = make_user('tdoc', role='doctor')
        self.admin = make_user('tadmin', role='admin')
        self.patient = make_patient(allergies='', medical_history='')

    def test_profile_says_not_documented_and_audits_view(self):
        self.client.force_login(self.doctor)
        r = self.client.get(reverse('patient_record', args=[self.patient.pk]))
        self.assertContains(r, 'Not documented - this does <b>not</b> mean “no known allergies”', html=False)
        self.assertNotContains(r, 'No known allergies')
        self.assertTrue(AuditEntry.objects.filter(action='patient_viewed', patient=self.patient, actor=self.doctor).exists())

    def test_timeline_links_abnormal_reading_to_staff_response(self):
        add_reading(self.patient, minutes_ago=30, hr=80)
        mon.record_observation(self.patient, {'oxygen_saturation': 87}, user=self.nurse)
        alert = Alert.objects.get()
        alert.acknowledge(self.doctor, 'at bedside')
        Prescription.objects.create(patient=self.patient, doctor=self.doctor.staff, medicine_name='X', dosage='1',
                                    frequency='OD', route='oral', priority='Low')
        doc = services.create_document(self.patient, upload('n.txt', b'note\n'), self.nurse)
        events = build_timeline(self.patient)
        kinds = [e.kind for e in events]
        for k in ('observation', 'abnormal', 'created', 'acknowledged', 'prescription', 'document_uploaded'):
            self.assertIn(k, kinds)
        self.assertEqual([e.at for e in events], sorted([e.at for e in events], reverse=True))
        ack = next(e for e in events if e.kind == 'acknowledged')
        self.assertEqual(ack.actor, self.doctor.get_full_name())
        abnormal = next(e for e in events if e.kind == 'abnormal')
        self.assertIn('SpO2 87', abnormal.extra['findings'][0])
        only = build_timeline(self.patient, categories=['abnormal', 'alert'])
        self.assertTrue(all(e.category in ('observation', 'alert') for e in only))
        self.assertTrue(all(e.kind != 'observation' for e in only))
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse('patient_timeline', args=[self.patient.pk]) + '?days=0').status_code, 200)

    def test_handover_from_records_with_two_person_receipt(self):
        add_reading(self.patient, minutes_ago=90)  # stale
        other = make_patient()
        mon.record_observation(other, {'heart_rate': 135}, user=self.nurse)
        s = build_summary(12)
        self.assertEqual(len(s['active_alerts']), 1)
        self.assertEqual([p['id'] for p in s['stale_or_missing']], [self.patient.pk])
        self.assertTrue(any('HR 135' in f['text'] for r in s['abnormal_readings'] for f in r['findings']))
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('handover_home'), {'hours': 12}).status_code, 403)
        self.client.force_login(self.nurse)
        self.client.post(reverse('handover_home'), {'hours': 12, 'notes': 'Recheck HR'})
        h = Handover.objects.get()
        self.assertEqual((h.prepared_by, h.notes), (self.nurse, 'Recheck HR'))
        self.assertEqual(h.snapshot['active_alerts'][0]['patient_id'], other.pk)
        self.client.post(reverse('handover_detail', args=[h.pk]))  # preparer cannot receive own handover
        h.refresh_from_db()
        self.assertIsNone(h.received_at)
        self.client.force_login(self.doctor)
        self.client.post(reverse('handover_detail', args=[h.pk]), {'note': 'clear'})
        h.refresh_from_db()
        self.assertEqual(h.received_by, self.doctor)
        self.assertEqual(AuditEntry.objects.filter(action__in=['handover_prepared', 'handover_received']).count(), 2)


class ResponseTimingTests(TestCase):
    def setUp(self):
        self.nurse = make_user('qnurse', role='nurse')
        self.patient = make_patient()

    def test_timing_against_demonstration_targets(self):
        now = timezone.now()
        mon.record_observation(self.patient, {'oxygen_saturation': 87}, user=self.nurse)
        a = Alert.objects.get()
        Alert.objects.filter(pk=a.pk).update(triggered_at=now - timedelta(minutes=12), created_at=now - timedelta(minutes=12))
        a.refresh_from_db()
        t = alert_timing(a, now)
        self.assertEqual((t['ack_minutes'], t['ack_status']), (None, 'overdue'))  # critical target 5 min
        self.assertAlmostEqual(t['waiting_ack'], 12, delta=0.2)
        Alert.objects.filter(pk=a.pk).update(acknowledged_at=now - timedelta(minutes=9), acknowledged_by=self.nurse,
                                             state='acknowledged')
        a.refresh_from_db()
        t = alert_timing(a, now)
        self.assertEqual((t['ack_minutes'], t['ack_status'], t['resolve_minutes']), (3.0, 'met', None))
        # Regression: pages must render alerts/audit rows that have NO responsible user (was HTTP 500).
        mon.record_observation(make_patient(), {'heart_rate': 140}, user=self.nurse)
        AuditEntry.record(None, 'document_extracted', detail='system action')
        self.client.force_login(make_user('qadmin', role='admin'))
        self.assertEqual(self.client.get(reverse('record_audit')).status_code, 200)
        self.assertEqual(self.client.get(reverse('alerts_list') + '?state=all').status_code, 200)
        self.client.force_login(self.nurse)
        r = self.client.get(reverse('alert_response') + '?days=1')
        self.assertEqual(r.context['r']['measured_ack'], 1)
        self.assertEqual(r.context['r']['median_ack'], '3 min')


# ------------------------------------------------------------------------- demo seed
@override_settings(ICU_DEMO_CREDENTIALS_FILE=os.path.join(tempfile.gettempdir(), 'icu_test_demo_credentials.txt'))
class DemoSeedRecordsTests(TempStorageMixin, TestCase):
    def run_seed(self, *args):
        with open(os.devnull, 'w') as sink:
            call_command('seed_icu_demo', *args, stdout=sink)

    def test_demo_documents_and_duplicate_scenario_are_isolated(self):
        real = make_patient(patient_id='REAL-77')
        services.create_document(real, upload('r.txt', b'real note\n'), None)
        self.run_seed('--with-demo-users')
        demo_docs = MedicalDocument.objects.filter(patient__patient_id__startswith='DEMO-')
        self.assertEqual(demo_docs.count(), 3)
        self.assertEqual(demo_docs.filter(review_status='confirmed').count(), 2)
        self.assertTrue(all(d.is_demo for d in demo_docs))
        rohan = Patient.objects.get(patient_id='DEMO-ICU-002')
        self.assertIn('Penicillin', rohan.allergies)
        self.assertIn(Patient.objects.get(patient_id='DEMO-ICU-008'), [p for p, _ in services.duplicate_candidates(rohan)])
        files_before = {d.file.path for d in demo_docs}
        self.run_seed('--refresh')
        self.assertEqual(MedicalDocument.objects.filter(patient__patient_id__startswith='DEMO-').count(), 3)
        self.assertFalse(any(os.path.exists(f) for f in files_before))  # old demo files removed from private storage
        self.assertEqual(MedicalDocument.objects.filter(patient=real).count(), 1)  # real record untouched
        self.assertTrue(Path(MedicalDocument.objects.get(patient=real).file.path).exists())
