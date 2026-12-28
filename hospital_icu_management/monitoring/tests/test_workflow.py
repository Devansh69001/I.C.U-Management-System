"""Observation -> evaluation -> alert lifecycle, against the isolated test database."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from alerts.models import Alert, AlertEvent
from monitoring import services
from patients.models import VitalReading

from .factories import add_reading, make_patient, make_user

NORMAL = dict(heart_rate=80, oxygen_saturation=97, blood_pressure_systolic=120,
              blood_pressure_diastolic=78, temperature=37.0)


def vit(**kw):
    d = dict(NORMAL)
    d.update(kw)
    return d


class ObservationWorkflowTests(TestCase):
    def setUp(self):
        self.nurse = make_user('wfnurse', role='nurse')
        self.patient = make_patient()

    def record(self, **kw):
        return services.record_observation(self.patient, vit(**kw), user=self.nurse)

    def test_observation_is_persisted_with_provenance(self):
        res = self.record()
        obs = VitalReading.objects.get(pk=res['observation'].pk)
        self.assertEqual(obs.source, VitalReading.SOURCE_MANUAL)
        self.assertEqual(obs.recorded_by, self.nurse)
        self.assertEqual(res['evaluation'].status, 'stable')
        self.assertEqual(Alert.objects.count(), 0)

    def test_invalid_observation_is_not_saved(self):
        with self.assertRaises(services.ObservationError) as ctx:
            self.record(oxygen_saturation=140)
        self.assertIn('oxygen_saturation', ctx.exception.errors)
        self.assertEqual(VitalReading.objects.count(), 0)

    def test_breach_creates_one_alert_with_full_context(self):
        res = self.record(oxygen_saturation=88)
        self.assertEqual(res['evaluation'].status, 'critical')
        alert = Alert.objects.get()
        self.assertEqual((alert.rule_key, alert.severity, alert.state), ('spo2_low', 'critical', 'open'))
        self.assertEqual(alert.observation, res['observation'])
        self.assertEqual(alert.observed_at, res['observation'].timestamp)
        self.assertEqual(alert.measured_value, '88 %')
        self.assertIn('below the high-priority limit', alert.reason)
        self.assertIsNotNone(alert.evaluated_at)
        self.assertEqual(list(alert.events.values_list('event_type', flat=True)), [AlertEvent.CREATED])

    def test_repeated_breach_updates_instead_of_duplicating(self):
        self.record(oxygen_saturation=88)
        self.record(oxygen_saturation=87)
        self.record(oxygen_saturation=89)
        alert = Alert.objects.get()
        self.assertEqual(alert.occurrence_count, 3)
        self.assertEqual(alert.measured_value, '89 %')
        self.assertEqual(alert.events.filter(event_type=AlertEvent.REPEATED).count(), 2)

    def test_escalation_reopens_and_changes_notification_token(self):
        self.record(oxygen_saturation=92)  # warning
        alert = Alert.objects.get()
        token_before = alert.notification_token
        alert.acknowledge(self.nurse)
        self.record(oxygen_saturation=88)  # critical
        alert.refresh_from_db()
        self.assertEqual(alert.severity, 'critical')
        self.assertEqual(alert.state, Alert.STATE_OPEN)
        self.assertIsNone(alert.acknowledged_at)
        self.assertNotEqual(alert.notification_token, token_before)
        self.assertTrue(alert.events.filter(event_type=AlertEvent.ESCALATED).exists())
        self.assertEqual(Alert.objects.count(), 1)

    def test_acknowledged_alert_is_not_reopened_by_same_severity(self):
        self.record(oxygen_saturation=88)
        alert = Alert.objects.get()
        token_before = alert.notification_token
        alert.acknowledge(self.nurse)
        self.record(oxygen_saturation=87)  # repeated breach, same severity (not an identical double-submit)
        alert.refresh_from_db()
        self.assertEqual(alert.state, Alert.STATE_ACKNOWLEDGED)
        self.assertEqual(alert.notification_token, token_before)

    def test_breach_after_recovery_reopens_and_notifies_again(self):
        t0 = timezone.now()
        services.record_observation(self.patient, {'oxygen_saturation': 88}, user=self.nurse, now=t0 - timedelta(minutes=10))
        alert = Alert.objects.get()
        token_before = alert.notification_token
        alert.acknowledge(self.nurse)
        services.record_observation(self.patient, {'oxygen_saturation': 97}, user=self.nurse, now=t0 - timedelta(minutes=5))
        alert.refresh_from_db()
        self.assertFalse(alert.condition_active)
        self.assertEqual(alert.notification_token, token_before)  # recovery itself is silent
        services.record_observation(self.patient, {'oxygen_saturation': 87}, user=self.nurse, now=t0)
        alert = Alert.objects.get()  # still one alert, not a duplicate
        self.assertEqual(alert.state, Alert.STATE_OPEN)
        self.assertIsNone(alert.acknowledged_at)
        self.assertTrue(alert.condition_active)
        self.assertNotEqual(alert.notification_token, token_before)
        self.assertTrue(alert.events.filter(event_type=AlertEvent.REOPENED).exists())

    def test_acknowledge_and_resolve_persist(self):
        self.record(heart_rate=135)
        alert = Alert.objects.get()
        self.assertTrue(alert.acknowledge(self.nurse, 'at bedside'))
        self.assertFalse(alert.acknowledge(self.nurse))  # idempotent
        fresh = Alert.objects.get(pk=alert.pk)
        self.assertEqual(fresh.state, 'acknowledged')
        self.assertEqual(fresh.acknowledged_by, self.nurse)
        self.assertTrue(fresh.resolve(self.nurse, 'reviewed'))
        fresh = Alert.objects.get(pk=alert.pk)
        self.assertEqual(fresh.state, 'resolved')
        self.assertEqual(fresh.resolution_note, 'reviewed')
        self.assertEqual(list(fresh.events.values_list('event_type', flat=True)),
                         ['created', 'acknowledged', 'resolved'])

    def test_new_breach_after_resolution_creates_new_alert(self):
        self.record(heart_rate=135)
        Alert.objects.get().resolve(self.nurse)
        self.record(heart_rate=136)
        self.assertEqual(Alert.objects.count(), 2)
        self.assertEqual(Alert.objects.filter(state='open').count(), 1)

    def test_recovery_marks_condition_cleared_but_keeps_alert_for_review(self):
        self.record(oxygen_saturation=88)
        self.record()  # back to normal
        alert = Alert.objects.get()
        self.assertFalse(alert.condition_active)
        self.assertEqual(alert.state, 'open')  # resolution is a human decision
        self.assertTrue(alert.events.filter(event_type=AlertEvent.CLEARED).exists())
        self.record(heart_rate=82)  # another normal reading (not an identical double-submit)
        self.assertEqual(alert.events.filter(event_type=AlertEvent.CLEARED).count(), 1)

    def test_unmeasured_parameter_does_not_clear_alert(self):
        self.record(oxygen_saturation=88)
        services.record_observation(self.patient, {'heart_rate': 80}, user=self.nurse)
        self.assertTrue(Alert.objects.get().condition_active)

    def test_backdated_observation_does_not_change_current_alerts(self):
        self.record()
        services.record_observation(self.patient, vit(oxygen_saturation=85, timestamp=timezone.now() - timedelta(hours=1)),
                                    user=self.nurse)
        self.assertEqual(Alert.objects.count(), 0)
        self.assertEqual(VitalReading.objects.count(), 2)

    def test_trend_alert_from_history(self):
        for i, hr in enumerate([82, 86, 91, 95, 99]):
            add_reading(self.patient, minutes_ago=75 - 15 * i, hr=hr)
        self.record(heart_rate=104)
        alert = Alert.objects.get()
        self.assertEqual((alert.rule_key, alert.kind, alert.severity), ('hr_trend_up', 'trend', 'warning'))

    def test_stale_and_no_data_status(self):
        ev, _ = services.evaluate_patient(self.patient)
        self.assertEqual(ev.status, 'no_data')
        add_reading(self.patient, minutes_ago=90)
        ev, _ = services.evaluate_patient(self.patient)
        self.assertEqual(ev.status, 'stale')

    def test_evaluation_alone_never_creates_alerts(self):
        add_reading(self.patient, spo2=80)  # inserted directly, bypassing the workflow
        for _ in range(3):
            services.evaluate_patient(self.patient)
            services.patient_summary(self.patient)
        self.assertEqual(Alert.objects.count(), 0)
