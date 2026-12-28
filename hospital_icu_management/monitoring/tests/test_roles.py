"""Role workflows, authorisation edge cases, admin metrics and data-integrity rules."""
import json
import os
import tempfile
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from alerts.models import Alert, AlertEvent
from doctor.models import Prescription
from equipment.models import Equipment
from monitoring import dashboards, services
from patients.models import Patient, VitalReading
from staff.models import Staff

from .factories import TEST_PASSWORD, add_reading, make_patient, make_user


def post_obs(client, patient, **vals):
    return client.post(reverse('monitoring_observation_create', args=[patient.pk]), json.dumps(vals),
                       content_type='application/json')


class LoginAndRedirectTests(TestCase):
    def setUp(self):
        self.admin = make_user('ladmin', role='admin')
        self.doctor = make_user('ldoc', role='doctor')
        self.nurse = make_user('lnurse', role='nurse')

    def login(self, username, role):
        return self.client.post(reverse('login'), {'username': username, 'password': TEST_PASSWORD, 'role': role})

    def test_each_role_logs_in_and_lands_on_its_own_dashboard(self):
        for user, role, template in ((self.admin, 'admin', 'monitoring/home_admin.html'),
                                     (self.doctor, 'doctor', 'monitoring/home_doctor.html'),
                                     (self.nurse, 'nurse', 'monitoring/home_nurse.html')):
            resp = self.login(user.username, role)
            self.assertRedirects(resp, '/', fetch_redirect_response=False)
            home = self.client.get('/')
            self.assertEqual(home.status_code, 200)
            self.assertTemplateUsed(home, template)
            self.client.get(reverse('logout'))
            self.assertEqual(self.client.get('/').status_code, 302)  # logged out

    def test_wrong_role_or_password_is_rejected(self):
        resp = self.login('lnurse', 'admin')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Selected role does not match your profile')
        self.assertNotIn('_auth_user_id', self.client.session)
        resp = self.client.post(reverse('login'), {'username': 'lnurse', 'password': 'wrong', 'role': 'nurse'})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_next_parameter_is_honoured(self):
        p = make_patient()
        url = reverse('patient_monitor', args=[p.pk])
        resp = self.client.post(reverse('login') + '?next=' + url,
                                {'username': 'lnurse', 'password': TEST_PASSWORD, 'role': 'nurse', 'next': url})
        self.assertRedirects(resp, url, fetch_redirect_response=False)


class RegistrationTests(TestCase):
    def data(self, **kw):
        d = dict(first_name='New', last_name='Person', username='newperson', email='n@example.test',
                 employee_id='EMP-NEW-1', phone='1', role='nurse', password1='Very-Long-Pass-123', password2='Very-Long-Pass-123')
        d.update(kw)
        return d

    def test_cannot_self_register_as_administrator(self):
        resp = self.client.post(reverse('register'), self.data(role='admin'))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(User.objects.filter(username='newperson').exists())

    def test_registration_creates_inactive_account_until_admin_approves(self):
        resp = self.client.post(reverse('register'), self.data())
        self.assertRedirects(resp, reverse('login'), fetch_redirect_response=False)
        user = User.objects.get(username='newperson')
        self.assertFalse(user.is_active)
        self.assertEqual(user.staff.role, 'nurse')
        self.client.post(reverse('login'), {'username': 'newperson', 'password': 'Very-Long-Pass-123', 'role': 'nurse'})
        self.assertNotIn('_auth_user_id', self.client.session)
        # a nurse cannot approve accounts; an administrator can
        self.client.force_login(make_user('appnurse', role='nurse'))
        self.assertEqual(self.client.post(reverse('approve_account', args=[user.staff.pk])).status_code, 403)
        self.client.force_login(make_user('appadmin', role='admin'))
        self.client.post(reverse('approve_account', args=[user.staff.pk]))
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_weak_password_and_duplicates_rejected(self):
        self.assertEqual(self.client.post(reverse('register'), self.data(password1='123', password2='123')).status_code, 400)
        make_user('taken', role='nurse')
        self.assertEqual(self.client.post(reverse('register'), self.data(username='taken')).status_code, 400)
        self.assertEqual(self.client.post(reverse('register'), self.data(employee_id='EMP-taken')).status_code, 400)


class AuthorisationTests(TestCase):
    def setUp(self):
        self.admin = make_user('aadmin', role='admin')
        self.doc1 = make_user('adoc1', role='doctor')
        self.doc2 = make_user('adoc2', role='doctor')
        self.nurse = make_user('anurse', role='nurse')
        self.nostaff = make_user('anostaff')
        self.patient = make_patient()

    def test_doctor_can_edit_only_own_prescription(self):
        rx = Prescription.objects.create(patient=self.patient, doctor=self.doc1.staff, medicine_name='X', dosage='1',
                                         frequency='daily', route='oral', priority='Low')
        self.client.force_login(self.doc2)
        self.assertEqual(self.client.get(reverse('prescription_update', args=[rx.pk])).status_code, 403)
        self.client.post(reverse('prescription_update', args=[rx.pk]), {'medicine_name': 'Changed'})
        rx.refresh_from_db()
        self.assertEqual(rx.medicine_name, 'X')
        self.client.force_login(self.doc1)
        self.assertEqual(self.client.get(reverse('prescription_update', args=[rx.pk])).status_code, 200)

    def test_nurse_cannot_delete_patients_or_manage_staff(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.post(reverse('patient_delete', args=[self.patient.pk])).status_code, 403)
        self.assertTrue(Patient.objects.filter(pk=self.patient.pk).exists())
        self.assertEqual(self.client.post(reverse('staff_create'), {'username': 'x'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('staff_update', args=[self.doc1.staff.pk]), {'role': 'admin'}).status_code, 403)
        self.doc1.staff.refresh_from_db()
        self.assertEqual(self.doc1.staff.role, 'doctor')
        self.client.force_login(self.admin)
        self.client.post(reverse('patient_delete', args=[self.patient.pk]))
        self.assertFalse(Patient.objects.filter(pk=self.patient.pk).exists())

    def test_administrator_cannot_record_observations_or_acknowledge(self):
        self.client.force_login(self.nurse)
        post_obs(self.client, self.patient, oxygen_saturation='88')
        alert = Alert.objects.get()
        self.client.force_login(self.admin)
        self.assertEqual(post_obs(self.client, self.patient, heart_rate='80').status_code, 403)
        r = self.client.post(reverse('alert_acknowledge', args=[alert.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Alert.objects.get().state, 'open')

    def test_rest_api_reads_need_a_role_and_writes_are_admin_only(self):
        url = '/api/patients/'
        self.client.force_login(self.nostaff)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.delete(f'{url}{self.patient.pk}/').status_code, 403)
        self.assertEqual(self.client.post('/api/staff/', {}).status_code, 403)
        self.assertTrue(Patient.objects.filter(pk=self.patient.pk).exists())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.delete(f'{url}{self.patient.pk}/').status_code, 204)

    def test_no_staff_profile_never_causes_server_errors(self):
        self.client.force_login(self.nostaff)
        self.assertEqual(self.client.get('/').status_code, 403)
        self.assertEqual(self.client.get(reverse('monitoring_alerts_feed')).status_code, 403)
        self.assertEqual(post_obs(self.client, self.patient, heart_rate='80').status_code, 403)
        self.assertEqual(self.client.post(reverse('nurse:admission_create'), {}).status_code, 403)


class DischargeTests(TestCase):
    def setUp(self):
        self.nurse = make_user('dnurse', role='nurse')
        self.patient = make_patient()
        self.client.force_login(self.nurse)

    def test_discharge_updates_state_and_closes_alerts_with_audit(self):
        post_obs(self.client, self.patient, oxygen_saturation='88')
        url = reverse('patient_discharge', args=[self.patient.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.patient.refresh_from_db()
        self.assertFalse(self.patient.is_admitted)
        self.assertIsNotNone(self.patient.discharge_date)
        alert = Alert.objects.get()
        self.assertEqual(alert.state, 'resolved')
        self.assertEqual(alert.events.last().message, 'Patient discharged from ICU')
        self.assertEqual(alert.resolved_by, self.nurse)
        d = self.client.get(reverse('monitoring_dashboard_api')).json()
        self.assertEqual(d['counts']['admitted'], 0)
        self.assertEqual(d['counts']['active_alerts'], 0)
        self.client.post(url)  # second discharge is a no-op
        self.assertEqual(Alert.objects.get().events.filter(event_type='resolved').count(), 1)


class AdminMetricsTests(TestCase):
    def setUp(self):
        self.nurse = make_user('mnurse', role='nurse')
        self.p1 = make_patient()
        self.p2 = make_patient()
        make_patient(is_admitted=False, discharge_date=timezone.now() - timedelta(hours=3))
        Equipment.objects.create(equipment_id='E1', equipment_name='A', equipment_type='M', location='ICU',
                                 purchase_date=date.today(), status='available')
        Equipment.objects.create(equipment_id='E2', equipment_name='B', equipment_type='M', location='ICU',
                                 purchase_date=date.today(), status='maintenance',
                                 next_maintenance_date=date.today() + timedelta(days=2))

    def test_metrics_come_from_the_database(self):
        now = timezone.now()
        services.record_observation(self.p1, {'oxygen_saturation': 88}, user=self.nurse, now=now)
        services.record_observation(self.p2, {'heart_rate': 120}, user=self.nurse, now=now)
        a = Alert.objects.get(patient=self.p1)
        Alert.objects.filter(pk=a.pk).update(triggered_at=now - timedelta(minutes=10))
        a.refresh_from_db()
        a.acknowledge(self.nurse)
        m = dashboards.admin_metrics(7)
        self.assertEqual(m['admitted'], 2)
        self.assertIsNone(m['capacity'])
        self.assertIsNone(m['occupancy_pct'])
        self.assertTrue(any('Bed capacity is not configured' in n for n in m['notes']))
        self.assertEqual(m['alerts']['unresolved'], 2)
        self.assertEqual((m['alerts']['critical'], m['alerts']['warning']), (1, 1))
        self.assertEqual((m['alerts']['open'], m['alerts']['acknowledged']), (1, 1))
        self.assertEqual(m['alerts']['median_ack'], '10 min')
        self.assertEqual(m['discharges_in_range'], 1)
        self.assertEqual({e['status']: e['n'] for e in m['equipment']}, {'available': 1, 'maintenance': 1})
        self.assertEqual(len(m['maintenance_due']), 1)
        self.assertEqual(m['observations_in_range'], 2)

    @override_settings(ICU_BED_CAPACITY='10')
    def test_occupancy_only_when_capacity_configured(self):
        m = dashboards.admin_metrics(1)
        self.assertEqual((m['capacity'], m['free_beds'], m['occupancy_pct']), (10, 8, 20))

    def test_admin_dashboard_and_audit_log_render_real_values(self):
        services.record_observation(self.p1, {'oxygen_saturation': 88}, user=self.nurse)
        self.client.force_login(make_user('madmin', role='admin'))
        resp = self.client.get('/?days=1')
        self.assertContains(resp, 'Not configured')
        self.assertEqual(resp.context['m']['alerts']['unresolved'], 1)
        log = self.client.get(reverse('audit_log') + '?type=created')
        self.assertEqual(len(log.context['events']), 1)
        self.assertContains(log, 'below the high-priority limit')


class ObservationIntegrityTests(TestCase):
    def setUp(self):
        self.nurse = make_user('inurse', role='nurse')
        self.patient = make_patient()
        self.client.force_login(self.nurse)

    def test_duplicate_submission_is_not_saved_twice(self):
        r1 = post_obs(self.client, self.patient, heart_rate='131', oxygen_saturation='95')
        r2 = post_obs(self.client, self.patient, heart_rate='131', oxygen_saturation='95')
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 409)
        self.assertEqual(VitalReading.objects.count(), 1)
        self.assertEqual(Alert.objects.get().occurrence_count, 1)
        # a different reading is accepted immediately
        self.assertEqual(post_obs(self.client, self.patient, heart_rate='133', oxygen_saturation='95').status_code, 201)

    def test_latest_reading_is_by_timestamp_not_insert_order(self):
        add_reading(self.patient, minutes_ago=1, hr=99)
        add_reading(self.patient, minutes_ago=40, hr=60)  # inserted later but older
        ev, latest = services.evaluate_patient(self.patient)
        self.assertEqual(latest.heart_rate, 99)
        self.assertEqual(ev.vitals['heart_rate']['value'], 99)

    def test_alert_history_is_complete_and_ordered(self):
        post_obs(self.client, self.patient, oxygen_saturation='92')
        post_obs(self.client, self.patient, oxygen_saturation='88')
        alert = Alert.objects.get()
        self.client.post(reverse('alert_acknowledge', args=[alert.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        post_obs(self.client, self.patient, oxygen_saturation='96')
        self.client.post(reverse('alert_resolve', args=[alert.pk]), {'note': 'reviewed'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        events = list(alert.events.values_list('event_type', 'actor__username'))
        self.assertEqual(events, [('created', None), ('escalated', None), ('acknowledged', 'inurse'),
                                  ('condition_cleared', None), ('resolved', 'inurse')])
        stamps = list(alert.events.values_list('created_at', flat=True))
        self.assertEqual(stamps, sorted(stamps))

    def test_improving_reading_keeps_highest_severity_until_resolved(self):
        post_obs(self.client, self.patient, oxygen_saturation='88')
        post_obs(self.client, self.patient, oxygen_saturation='92')  # improving but still below warning limit
        alert = Alert.objects.get()
        self.assertEqual(alert.severity, 'critical')
        self.assertIn('alert keeps highest severity', alert.events.last().message)
        self.assertTrue(alert.condition_active)
        self.assertEqual(services.evaluate_patient(self.patient)[0].status, 'warning')

    def test_unacknowledged_count_tracks_actions(self):
        post_obs(self.client, self.patient, oxygen_saturation='88')
        feed = lambda: self.client.get(reverse('monitoring_alerts_feed')).json()['unacknowledged']
        dash = lambda: self.client.get(reverse('monitoring_dashboard_api')).json()['counts']
        self.assertEqual((feed(), dash()['unacknowledged'], dash()['active_alerts']), (1, 1, 1))
        alert = Alert.objects.get()
        self.client.post(reverse('alert_acknowledge', args=[alert.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual((feed(), dash()['unacknowledged'], dash()['active_alerts']), (0, 0, 1))
        self.client.post(reverse('alert_resolve', args=[alert.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(dash()['active_alerts'], 0)

    def test_page_views_and_refreshes_have_no_side_effects(self):
        add_reading(self.patient, spo2=80)
        before = (VitalReading.objects.count(), Alert.objects.count(), AlertEvent.objects.count())
        for url in ('/', reverse('icu_dashboard'), reverse('patient_monitor', args=[self.patient.pk]),
                    reverse('monitoring_dashboard_api'), reverse('monitoring_alerts_feed'),
                    reverse('realtime_vitals_dashboard'), reverse('get_realtime_vitals')):
            for _ in range(3):
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual((VitalReading.objects.count(), Alert.objects.count(), AlertEvent.objects.count()), before)


@override_settings(ICU_DEMO_CREDENTIALS_FILE=os.path.join(tempfile.gettempdir(), 'icu_test_demo_credentials.txt'))
class DemoIsolationTests(TestCase):
    # Credentials created in the throw-away test database must never be written to the real
    # demo_credentials.local.txt, hence the settings override above.
    def run_seed(self, *args):
        with open(os.devnull, 'w') as sink:
            call_command('seed_icu_demo', *args, stdout=sink)

    def test_demo_refresh_never_touches_real_records(self):
        nurse = make_user('realnurse', role='nurse')
        real = make_patient(patient_id='REAL-0002')
        add_reading(real, minutes_ago=5)
        services.record_observation(real, {'oxygen_saturation': 85}, user=nurse)
        real_eq = Equipment.objects.create(equipment_id='REAL-EQ', equipment_name='Real', equipment_type='M',
                                           location='ICU', purchase_date=date.today(), status='broken')
        snapshot = lambda: (VitalReading.objects.filter(patient=real).count(), Alert.objects.filter(patient=real).count(),
                            AlertEvent.objects.filter(alert__patient=real).count(),
                            Equipment.objects.get(pk=real_eq.pk).status, Patient.objects.get(pk=real.pk).is_admitted)
        before = snapshot()
        self.run_seed('--with-demo-users')
        self.run_seed('--refresh')
        self.run_seed('--refresh')
        self.assertEqual(snapshot(), before)
        self.assertEqual(set(Staff.objects.filter(user__username__startswith='demo_').values_list('role', flat=True)),
                         {'admin', 'doctor', 'nurse'})

    def test_refresh_restores_demo_state_after_a_rehearsal(self):
        self.run_seed('--with-demo-users')
        meera = Patient.objects.get(patient_id='DEMO-ICU-001')
        nurse = User.objects.get(username='demo_nurse')
        services.record_observation(meera, {'oxygen_saturation': 87}, user=nurse)
        meera.is_admitted = False
        meera.save()
        self.run_seed('--refresh')
        meera.refresh_from_db()
        self.assertTrue(meera.is_admitted)
        self.assertFalse(Alert.objects.filter(patient=meera).exists())
        self.assertFalse(VitalReading.objects.filter(patient=meera).exclude(source='demo_seed').exists())
