"""HTTP-level tests: authentication, authorisation, CSRF, observation API, alert actions, feed."""
import json
import os
import wave
from datetime import timedelta

from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from alerts.models import Alert
from equipment.models import Equipment
from monitoring import services
from patients.models import Patient, VitalReading

from .factories import add_reading, make_patient, make_user


class ApiTests(TestCase):
    def setUp(self):
        self.nurse = make_user('apinurse', role='nurse')
        self.viewer = make_user('apiviewer')  # no staff profile -> read only
        self.patient = make_patient()
        self.obs_url = reverse('monitoring_observation_create', args=[self.patient.pk])

    def post_obs(self, client, data):
        return client.post(self.obs_url, json.dumps(data), content_type='application/json')

    # --- authentication -------------------------------------------------------------
    def test_anonymous_cannot_read_patient_data(self):
        c = Client()
        for url in (reverse('monitoring_alerts_feed'), reverse('monitoring_dashboard_api'),
                    reverse('monitoring_patient_api', args=[self.patient.pk])):
            r = c.get(url)
            self.assertEqual(r.status_code, 401, url)
        self.assertIn(c.get('/api/patients/').status_code, (401, 403))
        self.assertEqual(self.post_obs(c, {'heart_rate': 80}).status_code, 401)
        self.assertEqual(VitalReading.objects.count(), 0)

    def test_jwt_token_endpoint_exists_and_protects_api(self):
        r = self.client.post(reverse('token_obtain_pair'), {'username': 'apinurse', 'password': 'wrong'})
        self.assertEqual(r.status_code, 401)

    # --- authorisation --------------------------------------------------------------
    def test_user_without_clinical_role_cannot_record(self):
        self.client.force_login(self.viewer)
        r = self.post_obs(self.client, {'heart_rate': 80})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(VitalReading.objects.count(), 0)
        # an account without a staff role cannot read patient monitoring data either
        self.assertEqual(self.client.get(reverse('monitoring_patient_api', args=[self.patient.pk])).status_code, 403)

    def test_csrf_is_enforced_for_observation_entry(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.nurse)
        self.assertEqual(self.post_obs(c, {'heart_rate': 80}).status_code, 403)
        self.assertEqual(VitalReading.objects.count(), 0)

    # --- observation entry ----------------------------------------------------------
    def test_valid_observation_is_saved_evaluated_and_alerted(self):
        self.client.force_login(self.nurse)
        r = self.post_obs(self.client, {'heart_rate': '124', 'oxygen_saturation': '88',
                                        'blood_pressure_systolic': '118', 'blood_pressure_diastolic': '76',
                                        'temperature': '37.2', 'timestamp': '1999-01-01T00:00:00Z',
                                        'source': 'demo_seed'})
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body['evaluation']['status'], 'critical')
        self.assertEqual({a['rule_key'] for a in body['alert_actions']}, {'spo2_low', 'hr_high'})
        obs = VitalReading.objects.get()
        self.assertEqual(obs.source, 'manual')  # client cannot spoof provenance or time
        self.assertEqual(obs.timestamp.year >= 2025, True)
        # The new data is visible via the patient API (what the page re-renders from)
        p = self.client.get(reverse('monitoring_patient_api', args=[self.patient.pk])).json()
        self.assertEqual(p['history'][-1]['spo2'], 88)
        self.assertEqual(p['patient']['evaluation']['status'], 'critical')
        self.assertEqual(len(p['alerts']), 2)

    def test_invalid_observation_returns_field_errors(self):
        self.client.force_login(self.nurse)
        r = self.post_obs(self.client, {'heart_rate': 'fast', 'blood_pressure_systolic': '80',
                                        'blood_pressure_diastolic': '95'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.json()['errors']), {'heart_rate', 'blood_pressure_diastolic'})
        self.assertEqual(VitalReading.objects.count(), 0)
        r = self.client.post(self.obs_url, '{not json', content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_form_encoded_observation_also_works(self):
        self.client.force_login(self.nurse)
        r = self.client.post(self.obs_url, {'heart_rate': '80'})
        self.assertEqual(r.status_code, 201)

    # --- feed + alert actions -------------------------------------------------------
    def test_feed_is_read_only_and_reports_tokens(self):
        self.client.force_login(self.nurse)
        self.post_obs(self.client, {'oxygen_saturation': '88'})
        for _ in range(3):
            feed = self.client.get(reverse('monitoring_alerts_feed')).json()
        self.assertEqual(Alert.objects.count(), 1)
        self.assertEqual(len(feed['alerts']), 1)
        a = feed['alerts'][0]
        self.assertTrue(a['token'].startswith(f"{a['id']}:critical:"))
        self.assertEqual(feed['unacknowledged'], 1)
        self.assertIn('server_time', feed)

    def test_acknowledge_and_resolve_via_http(self):
        self.client.force_login(self.nurse)
        self.post_obs(self.client, {'oxygen_saturation': '88'})
        alert = Alert.objects.get()
        ack = reverse('alert_acknowledge', args=[alert.pk])
        self.assertEqual(self.client.get(ack).status_code, 405)  # state changes need POST
        r = self.client.post(ack, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.json()['alert']['state'], 'acknowledged')
        feed = self.client.get(reverse('monitoring_alerts_feed')).json()
        self.assertEqual(feed['unacknowledged'], 0)
        # non-JS form post redirects back
        r = self.client.post(reverse('alert_resolve', args=[alert.pk]), {'note': 'reviewed', 'next': '/alerts/'})
        self.assertRedirects(r, '/alerts/', fetch_redirect_response=False)
        self.assertEqual(Alert.objects.get().state, 'resolved')
        # open redirect is refused
        r = self.client.post(reverse('alert_resolve', args=[alert.pk]), {'next': 'https://evil.example/'})
        self.assertEqual(r['Location'], reverse('alerts_list'))

    def test_viewer_cannot_acknowledge(self):
        self.client.force_login(self.nurse)
        self.post_obs(self.client, {'oxygen_saturation': '88'})
        alert = Alert.objects.get()
        self.client.force_login(self.viewer)
        r = self.client.post(reverse('alert_acknowledge', args=[alert.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 403)
        self.assertEqual(Alert.objects.get().state, 'open')

    def test_dashboard_counts_from_database(self):
        make_patient(is_admitted=False)
        self.client.force_login(self.nurse)
        self.post_obs(self.client, {'oxygen_saturation': '88'})
        d = self.client.get(reverse('monitoring_dashboard_api')).json()
        self.assertEqual(d['counts']['admitted'], 1)
        self.assertEqual(d['counts']['status']['critical'], 1)
        self.assertEqual(d['counts']['active_critical'], 1)
        self.assertEqual(d['counts']['unacknowledged'], 1)
        self.assertEqual(d['patients'][0]['evaluation']['status'], 'critical')

    def test_simulator_requires_post_and_routes_through_engine(self):
        self.client.force_login(self.nurse)
        url = reverse('generate_patient_vital', args=[self.patient.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        r = self.client.post(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(VitalReading.objects.get().source, 'simulator')

    def test_realtime_api_latest_is_newest_reading(self):
        add_reading(self.patient, minutes_ago=30, hr=60)
        add_reading(self.patient, minutes_ago=1, hr=99)
        self.client.force_login(self.nurse)
        d = self.client.get(reverse('get_patient_vitals', args=[self.patient.pk])).json()
        self.assertEqual(d['latest']['heart_rate'], 99)


class AudioAssetTests(TestCase):
    def test_alert_sounds_exist_and_are_valid_wav(self):
        for name, min_s, max_s in (('audio/icu_alert.wav', 0.5, 1.2), ('audio/icu_alert_critical.wav', 0.9, 2.0)):
            path = finders.find(name)
            self.assertIsNotNone(path, name)
            with wave.open(path) as w:
                dur = w.getnframes() / w.getframerate()
                self.assertEqual((w.getnchannels(), w.getsampwidth()), (1, 2))
                self.assertTrue(min_s <= dur <= max_s, (name, dur))

    def test_base_template_wires_both_sounds(self):
        user = make_user('audiouser', role='nurse')
        self.client.force_login(user)
        html = self.client.get(reverse('home')).content.decode()
        self.assertIn('audio/icu_alert.wav', html)
        self.assertIn('audio/icu_alert_critical.wav', html)
        self.assertIn('id="sound-enable"', html)
        self.assertIn('js/icu_alerts.js', html)


class SeedCommandTests(TestCase):
    def run_seed(self, *args):
        with open(os.devnull, 'w') as sink:
            call_command('seed_icu_demo', *args, stdout=sink)

    def test_seed_is_idempotent_and_scoped_to_demo_patients(self):
        other = make_patient(patient_id='REAL-0001')
        add_reading(other)
        self.run_seed()
        demo = Patient.objects.filter(patient_id__startswith='DEMO-ICU-')
        self.assertEqual(demo.count(), 8)
        n_obs = VitalReading.objects.filter(patient__in=demo).count()
        n_alerts = Alert.objects.filter(patient__in=demo).count()
        self.assertGreater(n_alerts, 0)
        self.assertFalse(VitalReading.objects.filter(patient__in=demo).exclude(source='demo_seed').exists())

        self.run_seed()  # idempotent
        self.assertEqual(VitalReading.objects.filter(patient__in=demo).count(), n_obs)
        self.assertEqual(Alert.objects.filter(patient__in=demo).count(), n_alerts)

        self.run_seed('--refresh')  # re-anchors demo data only
        self.assertEqual(VitalReading.objects.filter(patient__in=demo).count(), n_obs)
        self.assertEqual(VitalReading.objects.filter(patient=other).count(), 1)
        self.assertTrue(Patient.objects.filter(pk=other.pk).exists())

        statuses = {p.patient_id: services.evaluate_patient(p)[0].status for p in demo.filter(is_admitted=True)}
        self.assertEqual(statuses, {'DEMO-ICU-001': 'stable', 'DEMO-ICU-002': 'critical',
                                    'DEMO-ICU-003': 'warning', 'DEMO-ICU-004': 'stale',
                                    'DEMO-ICU-005': 'no_data', 'DEMO-ICU-006': 'stable'})
        vikram = demo.get(patient_id='DEMO-ICU-007')
        self.assertFalse(vikram.is_admitted)
        self.assertIsNotNone(vikram.discharge_date)
        priya = Alert.objects.get(patient__patient_id='DEMO-ICU-006')
        self.assertEqual((priya.rule_key, priya.state, priya.condition_active), ('temp_high', 'open', False))
        self.assertEqual(Equipment.objects.filter(equipment_id__startswith='DEMO-EQ-').count(), 5)
        rohan = Alert.objects.get(patient__patient_id='DEMO-ICU-002', rule_key='spo2_low')
        self.assertEqual(rohan.severity, 'critical')
        self.assertTrue(rohan.events.filter(event_type='escalated').exists())
        kavya = set(Alert.objects.filter(patient__patient_id='DEMO-ICU-003').values_list('rule_key', flat=True))
        self.assertEqual(kavya, {'hr_trend_up', 'spo2_trend_down'})
        # Seeded alerts are historical, so first page load does not replay sound for them.
        self.assertFalse(Alert.objects.filter(triggered_at__gt=timezone.now() - timedelta(minutes=2)).exists())
