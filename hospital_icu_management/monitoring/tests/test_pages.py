"""Every HTML page x every role: allowed roles get HTTP 200 without template references to
missing fields; other roles get HTTP 403 (enforced on the server, not just hidden in the menu)."""
import copy
import re
from datetime import date

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from doctor.models import Prescription, TreatmentPlan
from equipment.models import Equipment
from nurse.models import Admission, PatientObservation

from .factories import add_reading, make_patient, make_user

INVALID = '@@INVALID[%s]@@'
_templates = copy.deepcopy(settings.TEMPLATES)
_templates[0]['OPTIONS']['string_if_invalid'] = INVALID

# Variables that are legitimately optional (absent GET parameters / optional form context).
ALLOWED_MISSING = {
    'request.GET.search', 'request.GET.status', 'object', 'form.instance.pk', 'next', 'data.first_name',
    # `user.staff` raises ObjectDoesNotExist for accounts without a Staff profile; Django then
    # substitutes the raw (unformatted) string_if_invalid, which is truthy inside {% if %} in this
    # test only. With the production setting ('') those pages correctly show "-".
    '%s',
}

ANY = {'admin', 'doctor', 'nurse'}


@override_settings(TEMPLATES=_templates)
class PagePermissionMatrixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {
            'admin': make_user('mxadmin', role='admin'),
            'doctor': make_user('mxdoc', role='doctor'),
            'nurse': make_user('mxnurse', role='nurse'),
        }
        cls.superuser = make_user('mxsuper', superuser=True)
        cls.nostaff = make_user('mxnostaff')
        cls.patient = make_patient()
        add_reading(cls.patient, minutes_ago=5)
        doctor, nurse = cls.users['doctor'].staff, cls.users['nurse'].staff
        cls.prescription = Prescription.objects.create(
            patient=cls.patient, doctor=doctor, medicine_name='Fictional med', dosage='1 unit',
            frequency='daily', route='oral', priority='Low')
        cls.plan = TreatmentPlan.objects.create(
            patient=cls.patient, doctor=doctor, treatment_type='Observation', description='Fictional',
            start_date=date.today(), priority='Low')
        cls.admission = Admission.objects.create(
            patient=cls.patient, nurse=nurse, admission_type='emergency', admission_date_time=timezone.now(),
            room_number='ICU-1', bed_number='1', chief_complaint='Fictional')
        cls.observation = PatientObservation.objects.create(patient=cls.patient, nurse=nurse, bp='120/80')
        from django.core.files.uploadedfile import SimpleUploadedFile
        from records import services as rs
        from records.models import Handover
        cls.document = rs.create_document(cls.patient, SimpleUploadedFile('n.txt', b'Diagnosis: test\n'),
                                          cls.users['nurse'])
        from records.handover import build_summary
        snap = build_summary(12)
        cls.handover = Handover.objects.create(prepared_by=cls.users['nurse'], period_start=snap['period_start'],
                                               period_end=snap['period_end'], snapshot=snap)
        cls.equipment = Equipment.objects.create(
            equipment_id='EQ-T1', equipment_name='Fictional monitor', equipment_type='Monitor',
            location='ICU', purchase_date=date.today(), status='available')

    def pages(self):
        p = self.patient.pk
        d = self.users['doctor'].staff.pk
        A, AN = {'admin'}, {'admin', 'nurse'}
        return [
            (reverse('home'), ANY), (reverse('icu_dashboard'), ANY), (reverse('patient_monitor', args=[p]), ANY),
            (reverse('alerts_list'), ANY), (reverse('alerts_list') + '?state=all', ANY),
            (reverse('audit_log'), A), (reverse('audit_log') + '?days=30&type=created', A),
            (reverse('patient_list'), ANY), (reverse('patient_detail', args=[p]), ANY),
            (reverse('patient_create'), AN), (reverse('patient_update', args=[p]), AN),
            (reverse('patient_delete', args=[p]), A),
            (reverse('staff_list'), ANY), (reverse('staff_detail', args=[d]), ANY),
            (reverse('staff_create'), A), (reverse('staff_update', args=[d]), A),
            (reverse('prescription_list'), ANY), (reverse('prescription_detail', args=[self.prescription.pk]), ANY),
            (reverse('prescription_create'), {'doctor'}),
            (reverse('prescription_update', args=[self.prescription.pk]), {'doctor'}),
            (reverse('treatment_plan_list'), ANY), (reverse('treatment_plan_detail', args=[self.plan.pk]), ANY),
            (reverse('treatment_plan_create'), {'doctor'}),
            (reverse('treatment_plan_update', args=[self.plan.pk]), {'doctor'}),
            (reverse('nurse:admissions_list'), ANY), (reverse('nurse:admission_detail', args=[self.admission.pk]), ANY),
            (reverse('nurse:admission_create'), {'nurse'}), (reverse('nurse:admission_update', args=[self.admission.pk]), AN),
            (reverse('nurse:treatment_history_list'), ANY),
            (reverse('nurse:treatment_history_detail', args=[self.observation.pk]), ANY),
            (reverse('nurse:treatment_history_create'), {'nurse'}),
            (reverse('equipment_list'), ANY), (reverse('equipment_detail', args=[self.equipment.pk]), ANY),
            (reverse('equipment_create'), A), (reverse('equipment_update', args=[self.equipment.pk]), A),
            (reverse('report_list'), ANY), (reverse('patient_vitals_detail', args=[p]), ANY),
            (reverse('realtime_vitals_dashboard'), ANY),
            (reverse('records_search'), ANY), (reverse('records_search') + '?q=Test', ANY),
            (reverse('patient_record', args=[p]), ANY), (reverse('patient_timeline', args=[p]), ANY),
            (reverse('patient_timeline', args=[p]) + '?days=0&cat=abnormal&cat=alert', ANY),
            (reverse('document_list'), ANY), (reverse('document_list') + '?status=pending&q=test', ANY),
            (reverse('document_upload'), ANY), (reverse('document_upload') + f'?patient={p}', ANY),
            (reverse('document_upload') + '?q=Test', ANY),
            (reverse('document_detail', args=[self.document.pk]), ANY),
            (reverse('duplicates_review'), A), (reverse('record_audit'), A),
            (reverse('handover_home'), ANY), (reverse('handover_home') + '?hours=24', ANY),
            (reverse('handover_detail', args=[self.handover.pk]), ANY),
            (reverse('alert_response'), ANY), (reverse('alert_response') + '?days=30&severity=critical', ANY),
        ]

    def check_page(self, url, expect_ok):
        problems = []
        try:
            resp = self.client.get(url)
        except Exception as exc:  # collect every failure, not just the first
            return [f'{url} -> {type(exc).__name__}: {str(exc)[:200]}']
        expected = 200 if expect_ok else 403
        if resp.status_code != expected:
            problems.append(f'{url} -> HTTP {resp.status_code}, expected {expected}')
        missing = set(re.findall(r'@@INVALID\[(.*?)\]@@', resp.content.decode())) - ALLOWED_MISSING
        if missing:
            problems.append(f'{url} -> missing {sorted(missing)}')
        return problems

    def test_role_matrix(self):
        problems = []
        for role, user in self.users.items():
            self.client.force_login(user)
            for url, allowed in self.pages():
                problems += [f'[{role}] {x}' for x in self.check_page(url, role in allowed)]
        self.assertEqual(problems, [], '\n'.join(problems))

    def test_superuser_without_profile_is_treated_as_administrator(self):
        self.client.force_login(self.superuser)
        problems = []
        for url, allowed in self.pages():
            problems += self.check_page(url, 'admin' in allowed)
        self.assertEqual(problems, [], '\n'.join(problems))

    def test_account_without_staff_profile_gets_no_access(self):
        self.client.force_login(self.nostaff)
        for url, _ in self.pages():
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 403, url)
            self.assertContains(resp, 'no staff role', status_code=403)
        for url in (reverse('profile'), reverse('settings')):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_profile_and_settings_for_each_role(self):
        for role, user in self.users.items():
            self.client.force_login(user)
            for url in (reverse('profile'), reverse('settings')):
                self.assertEqual(self.check_page(url, True), [], (role, url))

    def test_public_pages(self):
        for name in ('login', 'register'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_pages_require_login(self):
        for url, _ in self.pages():
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, url)
            self.assertIn('/login', resp['Location'], url)
