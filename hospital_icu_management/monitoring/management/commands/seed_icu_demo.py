"""Load FICTIONAL ICU demonstration patients and SYNTHETIC observations.

    python manage.py seed_icu_demo                      # create demo data if missing (idempotent)
    python manage.py seed_icu_demo --refresh            # reset demo data and re-anchor it to "now"
    python manage.py seed_icu_demo --with-demo-users    # also create demo_admin / demo_doctor / demo_nurse

Safety:
  * Only touches patients whose patient_id starts with DEMO-ICU-, equipment whose equipment_id
    starts with DEMO-EQ-, and the three demo_* accounts. Nothing else is read for deletion.
  * --refresh deletes observations, alerts and admission records belonging to DEMO-ICU-*
    patients ONLY, resets those patients' admission state, then regenerates everything
    relative to the current time. Real patients and their 2,520 historical readings are never touched.
  * Every synthetic reading is stored with source="demo_seed" and every demo record is labelled.
  * Readings are replayed chronologically through the real early-warning engine, so the resulting
    alerts are produced exactly as live observations would produce them (no hand-made alerts).
  * Deterministic: fixed series and offsets from "now"; running it twice gives the same result.

Scenarios:
  DEMO-ICU-001 Meera   stable                  -> use for the live "enter an abnormal observation" demo
  DEMO-ICU-002 Rohan   critical                -> SpO2 warning escalated to high priority + other breaches
  DEMO-ICU-003 Kavya   worsening trend         -> HR rising / SpO2 falling while still inside the limits
  DEMO-ICU-004 Arjun   stale + missing data    -> last observation 75 min ago, temperature not measured
  DEMO-ICU-005 Neha    no observations yet     -> status unknown, never shown as normal
  DEMO-ICU-006 Priya   acknowledge -> resolve  -> temperature alert whose latest readings are back in range
  DEMO-ICU-007 Vikram  discharged              -> appears in recent discharges, not on the ICU board
"""
import os
import secrets
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from django.core.files import File
from django.db.models import Q

from alerts.models import Alert
from records import services as record_services
from records.models import DuplicateFlag, MedicalDocument
from doctor.models import Prescription, TreatmentPlan
from equipment.models import Equipment
from monitoring import services
from nurse.models import Admission
from patients.models import Patient, VitalReading
from staff.models import Staff

DEMO_PREFIX = 'DEMO-ICU-'
NOTE = ('SYNTHETIC DEMONSTRATION PATIENT - fictional person, generated data. '
        'Not a real patient record. Scenario: {}')

# code, first, last, gender, dob, room, scenario, admitted_hours_ago, discharged_hours_ago
PATIENTS = [
    ('001', 'Meera', 'Demo', 'F', date(1968, 4, 12), 'ICU-D1', 'stable', 48, None),
    ('002', 'Rohan', 'Demo', 'M', date(1959, 9, 3), 'ICU-D2', 'critical (SpO2 escalation)', 26, None),
    ('003', 'Kavya', 'Demo', 'F', date(1975, 1, 27), 'ICU-D3', 'worsening trend', 10, None),
    ('004', 'Arjun', 'Demo', 'M', date(1982, 6, 18), 'ICU-D4', 'stale / missing observations', 72, None),
    ('005', 'Neha', 'Demo', 'F', date(1990, 11, 2), 'ICU-D5', 'admitted, no observations yet', 1, None),
    ('006', 'Priya', 'Demo', 'F', date(1971, 3, 9), 'ICU-D6', 'alert ready to acknowledge and resolve', 6, None),
    ('007', 'Vikram', 'Demo', 'M', date(1964, 8, 21), 'ICU-D7', 'discharged', 72, 20),
    # Same name and date of birth as DEMO-ICU-002 under a different ID: a duplicate registration
    # (e.g. an old OPD card) for the duplicate-detection / human-review scenario. Not admitted.
    ('008', 'Rohan', 'Demo', 'M', date(1959, 9, 3), '', 'duplicate registration of DEMO-ICU-002 (old OPD card)', None, None),
]

DEMO_DOCS_DIR = Path(__file__).resolve().parents[3] / 'records' / 'demo_documents'
# file, patient code, type, title, source facility, confirmed fields (None = leave for live review)
DEMO_DOCS = [
    ('rohan_previous_discharge_summary_scan.pdf', '002', 'discharge_summary', 'Previous admission discharge summary',
     'Rural District Hospital (fictional)', {
         'confirmed_summary': 'Admitted 24/02/2026 - 02/03/2026 with community-acquired pneumonia; discharged stable.',
         'confirmed_diagnoses': 'Community-acquired pneumonia, right lower lobe (Feb 2026)',
         'confirmed_medications': '\n'.join(['Tab. Azithromycin 500 mg once daily x 3 days',
                                             'Tab. Paracetamol 650 mg SOS for fever']),
         'confirmed_allergies': 'Penicillin (skin rash)', 'confirmed_lab_results': '',
         'document_date': date(2026, 3, 2)}),
    ('rohan_lab_report_scan.png', '002', 'lab_report', 'Blood tests - City General Hospital',
     'City General Hospital (fictional)', None),
    ('meera_prescription.txt', '001', 'prescription', 'Outpatient prescription - City Heart Clinic',
     'City Heart Clinic (fictional)', {
         'confirmed_summary': 'Long-term outpatient medicines.',
         'confirmed_diagnoses': 'Essential hypertension; Type 2 diabetes mellitus',
         'confirmed_medications': '\n'.join(['Tab. Amlodipine 5 mg once daily',
                                             'Tab. Metformin 500 mg twice daily after meals',
                                             'Tab. Atorvastatin 10 mg at night']),
         'confirmed_allergies': '', 'confirmed_lab_results': '', 'document_date': date(2026, 9, 5)}),
]

EQUIPMENT = [
    # id, name, type, location, status, next maintenance in days
    ('DEMO-EQ-001', 'Bedside monitor (demo) A', 'Patient monitor', 'ICU-D1', 'in-use', 30),
    ('DEMO-EQ-002', 'Bedside monitor (demo) B', 'Patient monitor', 'ICU-D2', 'in-use', 5),
    ('DEMO-EQ-003', 'Ventilator (demo) 1', 'Ventilator', 'ICU store', 'available', 60),
    ('DEMO-EQ-004', 'Infusion pump (demo) 1', 'Infusion pump', 'Biomed workshop', 'maintenance', 2),
    ('DEMO-EQ-005', 'Defibrillator (demo) 1', 'Defibrillator', 'ICU crash cart', 'available', 90),
]


def _series(code):
    """Return [(minutes_ago, hr, spo2, sbp, dbp, temp)] oldest first."""
    if code == '001':  # stable: every 15 min for 3 h, gentle noise, last reading 3 min ago
        hr = [76, 78, 75, 77, 79, 76, 74, 77, 78, 76, 75, 77, 76]
        sp = [98, 97, 98, 98, 97, 98, 98, 97, 98, 98, 97, 98, 98]
        sb = [122, 120, 121, 119, 123, 121, 120, 122, 121, 119, 120, 122, 121]
        db = [78, 77, 79, 76, 78, 77, 78, 79, 77, 76, 78, 77, 78]
        tp = [36.9, 37.0, 36.9, 37.0, 37.1, 37.0, 36.9, 37.0, 37.0, 36.9, 37.0, 37.1, 37.0]
        mins = [183 - 15 * i for i in range(13)]
    elif code == '002':  # breach: stable, then SpO2 92 (warning) at -23 min, 88 (high) at -8 min
        hr = [84, 85, 83, 86, 88, 87, 90, 92, 95, 99, 104, 112, 122]
        sp = [97, 97, 96, 97, 96, 96, 96, 95, 95, 95, 94, 92, 88]
        sb = [118, 117, 119, 116, 115, 116, 114, 112, 110, 108, 104, 101, 96]
        db = [76, 75, 77, 74, 74, 73, 72, 71, 70, 68, 66, 64, 60]
        tp = [37.2, 37.3, 37.2, 37.4, 37.5, 37.5, 37.6, 37.7, 37.8, 37.9, 38.0, 38.1, 38.3]
        mins = [188 - 15 * i for i in range(12)] + [8]
    elif code == '003':  # trend: HR 80 -> 106, SpO2 98 -> 94 over ~2.5 h, all inside limits
        hr = [80, 82, 81, 84, 87, 90, 93, 97, 100, 103, 106]
        sp = [98, 98, 98, 98, 97, 97, 96, 96, 95, 95, 94]
        sb = [124, 123, 125, 124, 122, 121, 120, 119, 118, 117, 116]
        db = [80, 79, 80, 79, 78, 78, 77, 76, 76, 75, 74]
        tp = [37.0, 37.0, 37.1, 37.1, 37.2, 37.2, 37.3, 37.4, 37.4, 37.5, 37.6]
        mins = [154 - 15 * i for i in range(11)]
    elif code == '004':  # stale: last observation 75 min ago, temperature not measured in the last two
        hr = [88, 86, 87, 85, 86]
        sp = [96, 96, 97, 96, 96]
        sb = [128, 126, 127, 125, 126]
        db = [82, 80, 81, 80, 81]
        tp = [37.3, 37.2, 37.2, None, None]
        mins = [195, 165, 135, 105, 75]
    elif code == '006':  # fever peak 38.4 °C 60 min ago -> warning alert; now back in range
        hr = [84, 85, 86, 88, 90, 92, 96, 94, 90, 86, 84]
        sp = [97, 97, 97, 97, 96, 96, 96, 96, 97, 97, 97]
        sb = [118, 119, 118, 120, 121, 122, 124, 123, 121, 120, 119]
        db = [76, 76, 75, 77, 78, 78, 79, 79, 78, 77, 76]
        tp = [37.0, 37.1, 37.2, 37.4, 37.6, 37.9, 38.4, 38.2, 37.8, 37.4, 37.1]
        mins = [150 - 15 * i for i in range(10)] + [4]
    elif code == '007':  # discharged patient: a few stable readings the day before discharge
        hr = [80, 78, 77, 76]
        sp = [97, 98, 98, 98]
        sb = [124, 122, 121, 120]
        db = [80, 79, 78, 78]
        tp = [37.1, 37.0, 37.0, 36.9]
        mins = [26 * 60, 25 * 60, 24 * 60, 23 * 60]
    else:
        return []
    return list(zip(mins, hr, sp, sb, db, tp))


class Command(BaseCommand):
    help = 'Load fictional ICU demonstration patients and synthetic observations (idempotent).'

    def add_arguments(self, parser):
        parser.add_argument('--refresh', action='store_true',
                            help='Reset DEMO-ICU-* patients only and regenerate their data relative to now.')
        parser.add_argument('--with-demo-users', action='store_true',
                            help='Create demo_admin, demo_doctor and demo_nurse accounts if they do not exist.')

    def handle(self, *args, refresh=False, with_demo_users=False, **options):
        if with_demo_users:
            self._demo_users()
        now = timezone.now()
        nurse = Staff.objects.filter(user__username='demo_nurse', role='nurse').first()
        self.doctor = Staff.objects.filter(user__username='demo_doctor', role='doctor').first()
        with transaction.atomic():
            for code, first, last, gender, dob, room, scenario, adm_h, dis_h in PATIENTS:
                self._patient(code, first, last, gender, dob, room, scenario, adm_h, dis_h, now, refresh, nurse)
            self._equipment(now)
            self._documents()
        self.stdout.write(self.style.SUCCESS('Demo data ready. All DEMO-* patients, readings and equipment are synthetic.'))

    def _patient(self, code, first, last, gender, dob, room, scenario, adm_h, dis_h, now, refresh, nurse):
        pid = DEMO_PREFIX + code
        admitted_at = now - timedelta(hours=adm_h) if adm_h is not None else None
        discharged_at = now - timedelta(hours=dis_h) if dis_h is not None else None
        state = dict(status='discharged' if dis_h is not None else ('admitted' if adm_h is not None else 'outpatient'),
                     room_number=room, is_admitted=adm_h is not None and dis_h is None,
                     admission_date=admitted_at, discharge_date=discharged_at,
                     allergies='', medical_history=NOTE.format(scenario), current_medications='')
        patient, created = Patient.objects.get_or_create(patient_id=pid, defaults=dict(
            first_name=first, last_name=last, date_of_birth=dob, gender=gender, blood_group='O+',
            phone='0000000000', email=None, address='Fictional address (demonstration only)',
            emergency_contact_name='Fictional contact', emergency_contact_phone='0000000000',
            emergency_contact_relationship='Fictional', **state))
        assert patient.patient_id.startswith(DEMO_PREFIX)  # never operate on a real record

        existing = VitalReading.objects.filter(patient=patient)
        if refresh:
            n_alerts = Alert.objects.filter(patient=patient).count()
            Alert.objects.filter(patient=patient).delete()
            n_obs = existing.count()
            existing.delete()
            Admission.objects.filter(patient=patient).delete()
            for doc in MedicalDocument.objects.filter(patient=patient):
                doc.file.delete(save=False)  # demo file in private storage
                doc.delete()
            DuplicateFlag.objects.filter(Q(patient_a=patient) | Q(patient_b=patient)).delete()
            Prescription.objects.filter(patient=patient).delete()
            TreatmentPlan.objects.filter(patient=patient).delete()
            for k, v in state.items():
                setattr(patient, k, v)
            patient.save()
            self.stdout.write(f'  {pid}: reset (removed {n_obs} demo observations, {n_alerts} demo alerts)')
        elif not created and (existing.exists() or code in ('005', '008')):
            self.stdout.write(f'  {pid}: already present - unchanged (use --refresh to re-anchor to now)')
            return

        series = _series(code)
        for minutes_ago, hr, sp, sb, db, tp in series:
            ts = now - timedelta(minutes=minutes_ago)
            services.record_observation(
                patient,
                {'timestamp': ts, 'heart_rate': hr, 'oxygen_saturation': sp,
                 'blood_pressure_systolic': sb, 'blood_pressure_diastolic': db, 'temperature': tp},
                user=None, source=VitalReading.SOURCE_DEMO,
                now=ts + timedelta(seconds=20))  # alerts appear as they would have in real time
        if nurse is not None and adm_h is not None and not Admission.objects.filter(patient=patient).exists():
            Admission.objects.create(
                patient=patient, nurse=nurse, admission_type='emergency' if code in ('002', '003') else 'transfer',
                admission_date_time=admitted_at, room_number=room, bed_number=room[-2:],
                chief_complaint=f'Synthetic demo admission - scenario: {scenario}',
                notes='Fictional demonstration record.')
        if code == '002' and self.doctor is not None and not TreatmentPlan.objects.filter(patient=patient).exists():
            TreatmentPlan.objects.create(
                patient=patient, doctor=self.doctor, treatment_type='Respiratory support review (demo)',
                description='Fictional demonstration plan: review oxygen therapy and re-assess hourly.',
                start_date=timezone.localdate(), priority='High', status='active')
            Prescription.objects.create(
                patient=patient, doctor=self.doctor, medicine_name='Paracetamol (demo)', dosage='1 g',
                frequency='6-hourly if febrile', duration='24 h', route='oral', priority='Medium',
                notes='Fictional demonstration record - not a real prescription.')
        alerts = Alert.objects.filter(patient=patient).count()
        self.stdout.write(f'  {pid} {first} {last} [{scenario}]: {len(series)} synthetic readings, '
                          f'{alerts} alert(s) raised by the engine')

    def _documents(self):
        uploader = User.objects.filter(username='demo_nurse').first()
        reviewers = {'002': User.objects.filter(username='demo_doctor').first(), '001': uploader}
        made = 0
        for fname, code, dtype, title, facility, confirmed in DEMO_DOCS:
            patient = Patient.objects.get(patient_id=DEMO_PREFIX + code)
            if MedicalDocument.objects.filter(patient=patient, title=title).exists():
                continue
            path = DEMO_DOCS_DIR / fname
            if not path.exists():
                self.stdout.write(f'  demo document missing: {fname} (run tools/make_demo_documents.py)')
                continue
            with open(path, 'rb') as fh:
                doc = record_services.create_document(
                    patient, File(fh, name=fname), uploader, document_type=dtype, title=title,
                    source='demo', source_facility=facility, is_demo=True)
            made += 1
            if confirmed and reviewers.get(code):
                data = {'document_type': dtype, 'title': title, 'source_facility': facility, 'review_note': 'Synthetic demo review',
                        **confirmed}
                record_services.confirm_document(doc, reviewers[code], data, append_allergies=True, append_history=True)
        self.stdout.write(f'  {made} synthetic demo document(s) attached through the normal intake path '
                          f'(validation, private storage, local OCR where available)')

    def _equipment(self, now):
        for eid, name, etype, loc, status, maint_days in EQUIPMENT:
            Equipment.objects.update_or_create(equipment_id=eid, defaults=dict(
                equipment_name=name, equipment_type=etype, category=etype, location=loc, status=status,
                purchase_date=date(2024, 1, 15), last_maintenance_date=now.date() - timedelta(days=60),
                next_maintenance_date=now.date() + timedelta(days=maint_days),
                notes='Fictional demonstration equipment record.'))
        self.stdout.write(f'  {len(EQUIPMENT)} DEMO-EQ-* equipment records ensured')

    def _demo_users(self):
        path = Path(getattr(settings, 'ICU_DEMO_CREDENTIALS_FILE', None)
                    or Path(settings.BASE_DIR).parent / 'demo_credentials.local.txt')
        created_lines = []
        for username, role, first, last in (('demo_admin', 'admin', 'Demo', 'Administrator'),
                                            ('demo_doctor', 'doctor', 'Demo', 'Doctor'),
                                            ('demo_nurse', 'nurse', 'Demo', 'Nurse')):
            user, created = User.objects.get_or_create(username=username, defaults={
                'first_name': first, 'last_name': last, 'email': f'{username}@example.test'})
            if created:
                password = os.getenv('ICU_DEMO_PASSWORD') or secrets.token_urlsafe(10)
                user.set_password(password)
                user.save()
                created_lines.append(f'{username} : {password}')
            Staff.objects.get_or_create(user=user, defaults={
                'role': role, 'employee_id': f'DEMO-{role.upper()}', 'shift': 'morning', 'department': 'ICU (demo)',
                'specialization': {'doctor': 'Critical care (demo)', 'nurse': 'ICU nursing (demo)'}.get(role, '')})
        if created_lines:
            with open(path, 'a', encoding='utf-8') as fh:
                fh.write(f'# Created {timezone.now():%Y-%m-%d %H:%M} by seed_icu_demo - local development only, do not commit\n')
                fh.write('\n'.join(created_lines) + '\n')
            self.stdout.write(f'  Created {len(created_lines)} demo account(s); credentials appended to {path} '
                              f'(git-ignored). Passwords not printed.')
        else:
            self.stdout.write('  Demo accounts already exist - passwords unchanged.')
