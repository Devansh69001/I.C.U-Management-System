# Early-warning engine — how it decides

Code: `hospital_icu_management/monitoring/engine.py` (pure Python, no database) and
`monitoring/services.py` (Django integration). **Rule-based. Not machine learning.**
All thresholds are **demonstration values**, broadly in line with commonly published adult
early-warning bands, **not clinically validated** and not a published scoring system. They must be set
and approved by clinicians before any real use. The engine supports decisions; it never diagnoses,
prescribes or orders treatment.

## Workflow

```
Observation received ─► validate ─► save VitalReading ─► evaluate (latest + 2 h history)
      ─► create / update / escalate Alert (+ AlertEvent) ─► notification feed ─► browser toast + sound
      ─► acknowledge (human) ─► resolve (human) or continued monitoring
```

Alerts change **only when a new observation is recorded**. Dashboards, polling and page reloads are read-only,
so they can never create or duplicate alerts.

## 1. Validation (`validate_observation`)

| Vital | Accepted input range | Notes |
|---|---|---|
| Heart rate | 20–250 bpm, whole number | |
| SpO₂ | 50–100 %, whole number | |
| Systolic / diastolic BP | 50–260 / 20–160 mmHg, whole numbers | both or neither; diastolic < systolic |
| Temperature | 30.0–43.0 °C, 0.1 resolution | |

Values outside these ranges are rejected as probable entry errors and nothing is saved. Blank values are stored as
**not measured**, never as normal. At least one vital is required. Booleans, NaN and infinity are rejected.
Timestamps must be time-zone aware and not more than 5 minutes in the future. Browser entries always use
server time, and a client cannot set the time or the data source.

## 2. Thresholds (latest observation)

A value **strictly below** a `low` limit or **strictly above** a `high` limit triggers the rule.

| Vital | Warning | High priority ("critical") | Rule keys |
|---|---|---|---|
| Heart rate | < 50 or > 110 bpm | < 40 or > 130 bpm | `hr_low`, `hr_high` |
| SpO₂ | < 94 % | < 90 % | `spo2_low` |
| Systolic BP | < 100 or > 160 mmHg | < 90 or > 180 mmHg | `sbp_low`, `sbp_high` |
| Diastolic BP | < 50 or > 100 mmHg | < 40 or > 110 mmHg | `dbp_low`, `dbp_high` |
| Temperature | < 36.0 or > 38.0 °C | < 35.0 or > 39.0 °C | `temp_low`, `temp_high` |

## 3. Worsening trends (history)

The trend window covers 120 minutes ending at the latest reading. A trend needs at least 4 readings and always produces a **warning**.

| Vital | Worsening direction | Minimum change, first → last |
|---|---|---|
| Heart rate | up | 15 bpm |
| SpO₂ | down | 4 % |
| Systolic BP | down | 20 mmHg |
| Temperature | up | 1.0 °C |

All of the following must hold:

1. The change between the first and last reading reaches the minimum.
2. At least 60 % of the step-to-step changes move in the worsening direction (or stay flat).
3. The least-squares slope points in the same direction.
4. The mean of the last third of readings has moved at least 75 % of the minimum change compared with the first third. This rejects zig-zag noise.

A trend is not reported for a vital that already has a threshold finding.

Example explanation: *"Worsening trend: Heart rate rose from 81 bpm to 106 bpm over 120 min (9 readings, +12.7 bpm/h)."*

## 4. Monitoring status

| Status | Meaning |
|---|---|
| `critical` | at least one high-priority finding |
| `warning` | at least one warning threshold or trend finding |
| `stable` | all **measured** vitals within limits |
| `stale` | latest observation older than 30 min; values are shown as *last known*, never as current or normal |
| `no_data` | no observations; status unknown |

Each evaluation returns a list of plain-language explanations, including the vitals that were not measured and whether enough data existed for trend analysis.

## 5. Alert lifecycle and de-duplication (`services.sync_alerts`)

- A patient has at most **one unresolved alert per rule key** (for example `spo2_low`).
- **Same or lower severity again:** the existing alert is updated (latest value, observation, occurrence count) and a "Breach persisted" event is logged. No new notification is sent.
- **Higher severity** (warning → high priority): the alert **escalates**. It is re-opened if it had been acknowledged, its `triggered_at` is reset, and it gets a new notification token, so it notifies once more.
- **Rule no longer firing on a reading that measured that vital:** the alert is marked "Latest reading back within limits" (`condition_active = False`). It stays open, because resolution is a deliberate human action.
- **Breach returns after recovery:** the same alert is re-opened, any acknowledgment is cleared, `triggered_at` is reset, and it notifies again.
- **Vital not measured:** the alert is left untouched. An unknown value is not treated as normal.
- **Acknowledge / resolve:** these record the user and time. Resolving also records an optional note. Every change is written to `AlertEvent`.
- **New breach after resolution:** a new alert is created.
- **Back-dated entries:** they are saved and charted but do not change the current alerts.

## 6. Notification policy (browser, `static/js/icu_alerts.js`)

- Every 5 s the page polls `/monitoring/api/alerts/feed/`, which is read-only.
- An alert's **notification token** is `alert id : severity : time raised`. A token causes a sound only if both of these are true:
  - this browser has never seen it before (seen tokens are stored in `localStorage`);
  - it was raised, escalated or re-opened within the last 120 s, measured in server time.

  Older unseen alerts are marked as seen silently, so opening or refreshing a page never replays sound.
- The poll timer runs in a Web Worker, because Chrome slows page timers in background tabs.
- Each notification plays its pattern twice, after a 0.4 s near-silent lead-in that wakes sleeping speakers or Bluetooth outputs.
- At most one notification sounds per poll cycle; the highest severity wins. There are two local files:
  - `static/audio/icu_alert.wav`: warning, 3 soft 660 Hz pulses, 0.86 s;
  - `static/audio/icu_alert_critical.wav`: high priority, 3 + 2 faster 880 Hz pulses, 1.46 s.

  The pulse-count convention is inspired by IEC 60601-1-8; these are not certified alarm signals. They are generated by `python manage.py generate_alert_sounds`.
- Sound requires a click on **Enable sound**, because browsers block autoplay. A **Mute** toggle is available. A rejected `play()` promise shows a message, and the visual toast and badge always appear regardless of audio.

## 7. Configuration

Override any value in `settings.ICU_MONITORING`, for example:

```python
ICU_MONITORING = {
    'STALE_AFTER_MINUTES': 60,
    'THRESHOLDS': {'heart_rate': {'warning_high': 100}},
    'TRENDS': {'oxygen_saturation': {'min_change': 3}},
}
```
