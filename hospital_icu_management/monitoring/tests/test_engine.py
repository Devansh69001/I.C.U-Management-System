"""Pure unit tests for the rule-based engine (no database)."""
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import TestCase

from monitoring import engine

NOW = datetime(2026, 10, 14, 10, 0, tzinfo=dt_tz.utc)


def obs(minutes_ago=0, **vals):
    base = dict(heart_rate=80, oxygen_saturation=97, blood_pressure_systolic=120,
                blood_pressure_diastolic=78, temperature=37.0)
    base.update(vals)
    base['timestamp'] = NOW - timedelta(minutes=minutes_ago)
    return base


class ValidationTests(TestCase):
    def v(self, **data):
        return engine.validate_observation(data, NOW)

    def test_valid_complete_observation(self):
        cleaned, errors = self.v(heart_rate='88', oxygen_saturation='97', blood_pressure_systolic='120',
                                 blood_pressure_diastolic='80', temperature='37.4')
        self.assertEqual(errors, {})
        self.assertEqual(cleaned['heart_rate'], 88)
        self.assertEqual(cleaned['temperature'], 37.4)
        self.assertEqual(cleaned['timestamp'], NOW)

    def test_missing_values_are_none_not_normal(self):
        cleaned, errors = self.v(heart_rate=90, temperature='')
        self.assertEqual(errors, {})
        self.assertIsNone(cleaned['temperature'])
        self.assertIsNone(cleaned['oxygen_saturation'])

    def test_requires_at_least_one_vital(self):
        _, errors = self.v()
        self.assertIn('__all__', errors)

    def test_rejects_non_numeric_and_fractional_integers(self):
        _, errors = self.v(heart_rate='abc', oxygen_saturation='97.5')
        self.assertIn('heart_rate', errors)
        self.assertIn('oxygen_saturation', errors)

    def test_rejects_implausible_values(self):
        _, errors = self.v(heart_rate=400, oxygen_saturation=101, temperature=50)
        self.assertEqual(set(errors), {'heart_rate', 'oxygen_saturation', 'temperature'})

    def test_bp_must_be_paired_and_ordered(self):
        _, errors = self.v(blood_pressure_systolic=120)
        self.assertIn('blood_pressure_systolic', errors)
        _, errors = self.v(blood_pressure_systolic=80, blood_pressure_diastolic=90)
        self.assertIn('blood_pressure_diastolic', errors)

    def test_rejects_future_and_naive_timestamps(self):
        _, errors = self.v(heart_rate=80, timestamp=NOW + timedelta(hours=1))
        self.assertIn('timestamp', errors)
        _, errors = self.v(heart_rate=80, timestamp=datetime(2026, 1, 1))
        self.assertIn('timestamp', errors)

    def test_rejects_booleans_and_nan(self):
        _, errors = self.v(heart_rate=True, oxygen_saturation='nan')
        self.assertIn('heart_rate', errors)
        self.assertIn('oxygen_saturation', errors)


class ThresholdTests(TestCase):
    def test_boundaries(self):
        c = engine.classify_value
        self.assertEqual(c('oxygen_saturation', 94)[0], 'normal')
        self.assertEqual(c('oxygen_saturation', 93)[0], 'warning')
        self.assertEqual(c('oxygen_saturation', 90)[0], 'warning')
        self.assertEqual(c('oxygen_saturation', 89)[0], 'critical')
        self.assertEqual(c('heart_rate', 110)[0], 'normal')
        self.assertEqual(c('heart_rate', 111), ('warning', 'hr_high', '> 110 bpm (warning)'))
        self.assertEqual(c('heart_rate', 131)[0], 'critical')
        self.assertEqual(c('heart_rate', 45)[1], 'hr_low')
        self.assertEqual(c('temperature', 38.0)[0], 'normal')
        self.assertEqual(c('temperature', 38.1)[0], 'warning')
        self.assertEqual(c('blood_pressure_systolic', 89)[0], 'critical')
        self.assertEqual(c('heart_rate', None)[0], 'unknown')

    def test_stable_patient(self):
        ev = engine.evaluate(obs(), [obs()], NOW)
        self.assertEqual(ev.status, 'stable')
        self.assertEqual(ev.findings, [])
        self.assertIn('within the configured demonstration limits', ev.explanation[0])

    def test_breach_is_explained(self):
        ev = engine.evaluate(obs(oxygen_saturation=88, heart_rate=115), [], NOW)
        self.assertEqual(ev.status, 'critical')
        keys = [f.rule_key for f in ev.findings]
        self.assertEqual(keys[0], 'spo2_low')  # most severe first
        self.assertIn('hr_high', keys)
        self.assertIn('SpO2 88 % is below the high-priority limit (< 90 %)', ev.findings[0].reason)
        self.assertEqual(ev.vitals['oxygen_saturation']['status'], 'critical')

    def test_no_data(self):
        ev = engine.evaluate(None, [], NOW)
        self.assertEqual(ev.status, 'no_data')
        self.assertEqual(ev.vitals['heart_rate']['status'], 'unknown')

    def test_stale_is_not_reported_as_normal(self):
        ev = engine.evaluate(obs(minutes_ago=45), [], NOW)
        self.assertTrue(ev.is_stale)
        self.assertEqual(ev.status, 'stale')
        self.assertIn('stale', ev.explanation[0])

    def test_missing_vitals_are_listed(self):
        ev = engine.evaluate(obs(temperature=None), [], NOW)
        self.assertIn('Temperature', ev.missing)
        self.assertEqual(ev.vitals['temperature']['status'], 'unknown')
        self.assertTrue(any('Not measured' in x for x in ev.explanation))

    def test_config_override(self):
        cfg = engine.build_config({'THRESHOLDS': {'heart_rate': {'warning_high': 100}}, 'STALE_AFTER_MINUTES': 5})
        self.assertEqual(cfg['THRESHOLDS']['heart_rate']['warning_low'], 50)  # untouched keys preserved
        ev = engine.evaluate(obs(heart_rate=105, minutes_ago=2), [], NOW, cfg)
        self.assertEqual(ev.status, 'warning')
        self.assertEqual(engine.DEFAULT_CONFIG['THRESHOLDS']['heart_rate']['warning_high'], 110)


class TrendTests(TestCase):
    def rising(self, values, key='heart_rate', step=15):
        n = len(values)
        return [obs(minutes_ago=step * (n - 1 - i), **{key: v}) for i, v in enumerate(values)]

    def test_rising_heart_rate_trend_within_limits(self):
        hist = self.rising([82, 86, 91, 95, 99, 104])
        ev = engine.evaluate(hist[-1], hist, NOW)
        self.assertEqual(ev.status, 'warning')
        f = ev.findings[0]
        self.assertEqual((f.rule_key, f.kind, f.severity), ('hr_trend_up', 'trend', 'warning'))
        self.assertIn('rose from 82 bpm to 104 bpm over 75 min (6 readings', f.reason)
        self.assertEqual(ev.vitals['heart_rate']['status'], 'trend')

    def test_falling_spo2_trend(self):
        hist = self.rising([99, 98, 97, 96, 95], key='oxygen_saturation')
        ev = engine.evaluate(hist[-1], hist, NOW)
        self.assertEqual([f.rule_key for f in ev.findings], ['spo2_trend_down'])

    def test_needs_minimum_readings(self):
        hist = self.rising([80, 90, 100])
        ev = engine.evaluate(hist[-1], hist, NOW)
        self.assertEqual(ev.findings, [])
        self.assertTrue(any('at least 4 readings' in x for x in ev.explanation))

    def test_noisy_series_is_not_a_trend(self):
        hist = self.rising([80, 100, 78, 102, 79, 98])
        ev = engine.evaluate(hist[-1], hist, NOW)
        self.assertNotIn('hr_trend_up', [f.rule_key for f in ev.findings])

    def test_readings_outside_window_ignored(self):
        hist = self.rising([70, 75, 80, 85, 90], step=60)  # spans 4 h; window is 2 h
        ev = engine.evaluate(hist[-1], hist, NOW)
        self.assertEqual(ev.findings, [])

    def test_trend_suppressed_when_threshold_already_fires(self):
        hist = self.rising([95, 100, 106, 112, 118])
        ev = engine.evaluate(hist[-1], hist, NOW)
        self.assertEqual([f.rule_key for f in ev.findings], ['hr_high'])
