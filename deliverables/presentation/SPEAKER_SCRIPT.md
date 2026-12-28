# Seven-minute speaker script

The same text is in each slide's **speaker notes**. Target pace is about 140 words per minute.

| Slide | Time | Cumulative |
|---|---|---|
| 1 Problem | 1:15 | 1:15 |
| 2 Solution | 1:00 | 2:15 |
| Live demo | 2:00 | 4:15 |
| 3 Competition | 1:00 | 5:15 |
| 4 Feasibility | 1:00 | 6:15 |
| 5 Impact | 0:45 | 7:00 |

---

## Slide 1: Problem Statement & Need Identification (1:15)

In an ICU, a patient rarely deteriorates without warning. A large US registry study, by Andersen and colleagues in *Resuscitation*, found that almost six in ten adults had at least one abnormal vital sign one to four hours before an in-hospital cardiac arrest.

So the data is there. The problem is acting on it in time. Nurses watch several beds, and the monitors around them are very noisy. A UCSF study by Drew and colleagues counted 187 audible alarms per ICU bed per day, and almost 89 per cent of the arrhythmia alarms they reviewed were false. The Joint Commission has linked alarm failures to patient deaths.

Early-warning scores such as NEWS2 help, but they are calculated by hand, at intervals, and nobody records who saw an alert and what they did.

These statistics come from published research, not from our product. The gap we address is turning every new reading into a timely, explained, acknowledged response.

## Slide 2: Proposed Solution & Approach (1:00)

We built a working prototype on top of our hospital ICU management system. When a nurse records an observation, the server validates it and saves it to the database. A rule-based early-warning engine then evaluates it, against configurable limits and against the last two hours of history.

If something is wrong, the system raises an alert that says exactly why. For example: SpO2 87 per cent is below the high-priority limit of 90. Repeated readings update the same alert instead of flooding staff, and a worsening alert escalates and notifies again.

Each new alert appears on screen and plays a short local sound: one pattern for warnings, a more urgent one for high priority. Staff acknowledge and resolve alerts, and every step is kept in an audit history. Let me show you. One thing first: the monitoring is simulated. No bedside device is connected.

## Live demo (2:00), following `docs/DEMO_RUNBOOK.md`

1. "This dashboard is live from the database. Five fictional patients, sorted by urgency: one critical, one warning on trend alone, one with stale data, and one with no data. Stale data is never shown as normal."
2. Open Meera (stable). "Stable, with a plain-language reason."
3. Enter HR 118, SpO2 87, BP 112/72, Temp 37.6, then click **Save & evaluate**. "Saved, evaluated, and the alert has been raised. You heard the high-priority tone. It plays once."
4. Wait a moment. "No repeat. Polling never replays an old alert."
5. Click **Acknowledge**, then press F5. "Acknowledged by the nurse, with a timestamp. After a refresh, everything persists."
6. Open Kavya. "No value has crossed a limit, but the heart rate rose 25 beats per minute in two hours. That is a worsening-trend warning."

## Slide 3: Competitive Analysis & Technical Differentiation (1:00)

We are not claiming that patient monitoring or alarms are new. Bedside monitors are continuous and certified, but their alarms are mostly single-parameter and noisy. Early-warning scores like NEWS2 are validated and simple, but manual and intermittent. Commercial surveillance and predictive platforms exist, but they typically need enterprise licensing and integration, and their scores can be hard to interpret at the bedside.

Our difference is narrow and concrete. Every alert names the rule, the value, the limit and the observation that triggered it. Alerts are de-duplicated and escalated by policy, and acknowledgment is recorded. It all runs on an open, low-cost stack.

Our engine is rule-based, not machine learning. An ML anomaly model is future work, and it would have to be validated on real data before we claim anything for it. Our evidence today is functional testing, 54 automated tests and 17 browser checks, not clinical outcomes.

## Slide 4: Feasibility & Implementation Strategy (1:00)

This is real, running software. It has a browser interface, Django views and a REST API, a separate monitoring service, and a MySQL database that stores readings, alerts and the alert history.

We verified it with 54 automated tests on an isolated test database and 17 browser checks. Those checks include that new alerts play the right sound, old ones never replay, mute works, and visual alerts survive if audio is blocked. Our database changes were additive and backed up, and no existing records were lost.

During the upgrade we found and fixed a real security gap: the patient API was readable without logging in. Now every page and API requires authentication, with role checks and CSRF protection.

Now the honest risks. There is no live device feed yet. The thresholds are demonstration values. Nothing here is clinically validated. That needs clinicians, anonymised data and ethics approval.

## Slide 5: Impact, Scalability & Future Scope (0:45)

Our users are ICU nurses and intensivists who need one prioritised, explained view of who needs attention now. Our likely buyers are small and mid-size hospitals and step-down units that cannot afford enterprise surveillance platforms. The business model, a per-bed subscription or an on-premise licence, is a hypothesis we still have to test.

Our path is deliberately careful. First, clinicians review the thresholds. Then we replay anonymised historical data. Then we run a silent shadow pilot in one unit, where staff do not see the alerts, and compare the results with the existing alarms. After that come device and EHR integration through HL7 or FHIR, and an ML model measured against our rules.

Our ask today is clinical mentorship and a partner ICU for that evaluation. Thank you.
