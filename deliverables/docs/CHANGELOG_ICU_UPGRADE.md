# Changelog: ICU monitoring upgrade (2026-10-13)

- **Branch:** `icu-monitoring-upgrade`, created from `main` @ `1d70b1d`. Nothing is committed yet.
- **Backups:** full `mysqldump`, Django `dumpdata`, and a source zip, all in `..\backups\pre_upgrade_20261013_140030\` (outside the repository).

## Defects found and fixed (each confirmed before fixing)

| # | Defect (evidence) | Fix | Files |
|---|---|---|---|
| 1 | **Patient data readable without login.** An anonymous `GET /api/patients/` returned 200 with all patients; DRF had no default permission class. | `IsAuthenticated` is now the default, plus session auth for the browser and JWT token endpoints (JWT auth was configured, but there was no way to obtain a token). | `settings.py`, `api/urls.py` |
| 2 | **`/alerts/` was public**, and listed patients with free-text status "Critical" through fields that no longer exist (`bp`, `oxygen`). | Rewritten to show real `Alert` records; login required. | `alerts/views.py`, `monitoring/views.py`, `templates/alerts/alerts_list.html` |
| 3 | **Alert toasts re-fired for every critical patient on every page load**; the beep only played on `/alerts/`. | Replaced by a feed-driven notifier with de-duplication, enable/mute controls and a visual fallback. | `templates/base.html`, `static/js/icu_alerts.js`, `context_processors.py` |
| 4 | **"Latest" vital was actually the oldest.** The real-time API ordered readings ascending and then took `[0]` / `.first()`; it also charted the *first* 20 readings of the hour. | Uses the newest reading, and the newest N readings in chronological order. | `vitals/views.py` |
| 5 | **Opening the Real-Time page wrote data.** It auto-generated 5 batches of readings via **GET**. | The page is read-only. The simulator needs an explicit button and **POST + CSRF**, readings are tagged `source=simulator`, and they pass through the engine. | `vitals/views.py`, `templates/vitals/realtime_dashboard.html` |
| 6 | **Two inconsistent copies of the vital-sign ranges** (Python and JS). | The server uses the engine's single configurable threshold set. | `vitals/views.py` |
| 7 | Simulator temperature drifted ±5 % (about ±1.9 °C) per reading, and diastolic BP could exceed systolic. | Temperature drift is ±0.3 °C, and diastolic is kept below systolic. | `vitals/views.py` |
| 8 | **Duplicate URL patterns:** `profile/`, `reports/` included twice, doubled doctor create routes. | Removed the duplicates. | `urls.py`, `doctor/urls.py` |
| 9 | **Wrong delete URL:** `/patients/patients/<pk>/delete/`. | Now `/patients/<pk>/delete/`. | `patients/urls.py` |
| 10 | **Shadowed duplicate views:** `prescription_create`, `treatment_plan_create` and `admission_create` were each defined twice. | Kept the active definitions and removed the dead ones. | `doctor/views.py`, `nurse/views.py` |
| 11 | **HTTP 500 for accounts without a Staff profile** (`request.user.staff`) on create views. | `accounts.permissions.get_staff()` returns a friendly error message instead. | `accounts/permissions.py`, `doctor/views.py`, `nurse/views.py` |
| 12 | **Template/model field mismatches**, found by an automated page smoke test: `blood_type`, `phone_number`, `get_status_display`, `room_assignment`, `prescription.medicine/date/instructions`, `treatment_plan.diagnosis/plan/end_date/notes`, `admission.admission_date/status`, `patient.admission_set`/`prescription_set`. | Corrected to the real field names. | 9 templates |
| 13 | **Dashboard counts were wrong:** "ICU Occupied" counted `status='admitted'` (no such data), and the alerts panel was hard-coded empty. | The new dashboard is computed from `is_admitted`, the latest observations and real alerts. | `hospital_icu_management/views.py`, `monitoring/*` |
| 14 | `PatientVital` model had **no migration or table**. It was unused, and every `makemigrations` run produced a pending change. | Investigated, then added `vitals/0001_initial`. This creates an empty table only. | `vitals/migrations/0001_initial.py` |
| 15 | `accounts` and `api` were imported but **not registered** in `INSTALLED_APPS`. | Registered. Neither has models, so no schema change. | `settings.py` |
| 16 | No way to admit a patient to the ICU from the UI (`is_admitted` was not in the form). | Added an "Admitted to ICU" checkbox, and the admission time is set automatically. | `patients/forms.py`, `patients/views.py`, `patient_form.html` |
| 17 | CDN-only Bootstrap, icons and Chart.js, plus an unused jQuery, would break the demo offline. | Pinned copies are served from `static/vendor/` (MIT licences included); jQuery removed. | `templates/*`, `static/vendor/` |
| 18 | `TIME_ZONE='UTC'`, so the UI showed UTC times. | Display time zone comes from env, default `Asia/Kolkata`. Storage stays UTC. | `settings.py` |

## New functionality

- **`monitoring` app:**
  - `engine.py`: validation, thresholds, trends, explanations.
  - `services.py`: persist, evaluate, alert lifecycle.
  - `views.py` / `urls.py`: dashboard, patient monitor, JSON APIs, acknowledge/resolve.
  - Management commands: `seed_icu_demo`, `generate_alert_sounds`.
- **Alert model extended** (additive migration `alerts/0002`): severity, rule key, kind, parameter, measured value, threshold, reason, triggering observation, observed/evaluated/triggered times, occurrence count, condition-active flag, state (open, acknowledged, resolved), acknowledged/resolved by and at, and resolution note. Adds **`AlertEvent`** for the audit trail.
- **`VitalReading.source`** (manual, simulator, synthetic demo, or legacy) and **`recorded_by`**, via additive migration `patients/0007`. The existing 2,520 rows are kept and labelled `unknown`.
- **UI:** ICU dashboard (home), patient monitor page with an observation form, charts with limit lines, alert history page, sound controls, unacknowledged badge, and a prototype disclaimer on every page.
- **Audio:** `static/audio/icu_alert.wav` (warning) and `icu_alert_critical.wav` (high priority), generated locally. `beep.mp3` is a valid MP3 and is left in place but no longer used.
- **Tests:** 54 automated tests (`monitoring/tests/`).
- **Browser check:** a 17-step Playwright/Edge check (`tools/e2e_demo_check.py`).

## Database changes applied to the live database (after testing on the isolated test DB)

```
patients.0007_vitalreading_recorded_by_vitalreading_source   ADD COLUMN x2 (nullable / default)
alerts.0002_alertevent_...                                    ADD COLUMN x20, CREATE TABLE alerts_alertevent, indexes
vitals.0001_initial                                           CREATE TABLE vitals_patientvital (empty)
```

- No column was dropped or altered destructively.
- Row counts are unchanged: VitalReading 2520 → 2520, Patient 3 → 3, Alert 0 → 0.
- Afterwards, `seed_icu_demo` added 5 fictional `DEMO-ICU-*` patients, their synthetic readings, and two demo accounts.

---

# Iteration 2: role-based business prototype (2026-10-13, afternoon)

No schema migrations. All changes are code, templates and demo data.

## Defects found and fixed

| # | Defect (evidence) | Fix |
|---|---|---|
| 19 | **Privilege escalation:** the public registration form offered "Admin Staff", so anyone could create an administrator account. | Self-registration offers Doctor or Nurse only, applies Django password validators, and creates the account **inactive**. Administrators approve it on the Staff page (`approve_account`). |
| 20 | **No server-side role checks:** any logged-in account, including 13 without a staff profile, could create or delete patients, edit staff and equipment, prescribe, and write through the API. | `accounts/permissions.py` (`role_required`, `any_role`, `RoleApiPermission`) applied to every view. API writes are admin-only. Accounts without a role see an "Access restricted" page. |
| 21 | **Registration crashed** after the first account: the active view ignored `employee_id`, which is unique. | Uses the hardened `accounts.views.register_view`. |
| 22 | **Doctors could edit other doctors' records** through URL manipulation. | Author-only edit check on prescriptions and treatment plans. |
| 23 | **Double-submit created duplicate observations.** | An identical manual observation by the same user within 15 s is refused with HTTP 409 and a clear message. Access is serialised per patient. |
| 24 | **Seed/replayed audit events were timestamped "now".** | Engine events use the evaluation time (`Alert.log(at=...)`). |
| 25 | **Tests wrote demo passwords into the real `demo_credentials.local.txt`.** | The path is configurable (`ICU_DEMO_CREDENTIALS_FILE`) and tests use a temp file. The live file was cleaned to one entry per account, each verified against the database. |
| 26 | `error` messages rendered unstyled (no `alert-danger` mapping). | `MESSAGE_TAGS`. |
| 27 | Settings page was a placeholder; the login page had a dead "Terms" `#` link. | Real settings (password change, sound test, preference reset). Login and register pages redesigned. |

## New functionality

- **Role home pages** (`monitoring/dashboards.py`):
  - **Administrator operations overview:** admitted count; occupancy only if `ICU_BED_CAPACITY` is configured; unresolved, open and acknowledged alerts; median time to acknowledge and resolve; admissions and discharges in range; equipment status and maintenance due; staff availability; pending accounts; observations by source; latest audit events; 24 h / 7 d / 30 d filter.
  - **Doctor dashboard:** abnormal readings with explanations, live alert panel, own treatment plans and prescriptions.
  - **Nurse dashboard:** live unacknowledged-alert panel with acknowledge/resolve and confirmations, observations due (stale or no data), own recent observations.
- **Alert audit log** page for admins, with period and event-type filters.
- **Discharge** action: sets the discharge time, removes the patient from the ICU boards, and closes open alerts with the audit note "Patient discharged".
- **Sound:** a Web Audio synthesized fallback when a file is missing or undecodable; `testSound` / `resetPreferences`; sound controls are hidden for accounts without a role.
- **Navigation:** role-specific sidebar, role chip in the navbar, and action buttons shown only when the server would allow them.
- **Demo data:**
  - `demo_admin` added.
  - New scenarios: Priya (alert ready to acknowledge and resolve) and Vikram (discharged).
  - Demo admissions, a demo prescription and plan, and 5 `DEMO-EQ-*` equipment rows.
  - `--refresh` also resets the demo patients' admission state.
- **Tests:** 80 in total (was 54), including a 39-page × role permission matrix. Browser check `tools/e2e_roles_check.py` (39 steps).

---

# Iteration 3: CarePulse centralized patient record hub (2026-10-13, evening)

**Database:** one additive migration, `records.0001_initial`, which creates 4 new tables. Backed up first to `backups/pre_carepulse_20261013_152415/`.

## New

- **`records` app:** patient search with identity display, same-name and possible-duplicate warnings, and human duplicate review (no automatic merge).
  - **Patient master profile:** sourced allergies, history, diagnoses, prescriptions, plans, admissions, alerts and documents; "Not documented" is never shown as negative.
  - **Chronological timeline,** including a deterioration view.
- **Document intake:**
  - extension and magic-byte validation;
  - private storage with an authenticated, audited file view;
  - **local OCR through the Windows built-in engine** (no new dependency) with a manual fallback;
  - rule-based unverified suggestions plus an identity check;
  - clinician confirmation with a mandatory "checked against original" box;
  - explicit append-only updates to the patient record;
  - rejection with reason; full-text document search.
- **Shift handover:** summary built from records, snapshot signed by the preparer, receipt confirmed by a different clinician.
- **Alert response tracker:** time to acknowledge and resolve, overdue alerts against configurable *demonstration* targets, responders, daily trend chart. Response timing is also added to the alert centre, which now has a patient filter.
- **ICU command centre:** status filter, search and sort.
- **Admin overview:** document oversight, duplicate flags, handovers, response against targets.
- **Doctor and nurse dashboards:** record search panel, review queue, handover status.
- **Record access audit** (views, uploads, file opens, confirmations, rejections, appends, duplicates, handovers).
- **CarePulse branding;** navigation reorganised around the record hub.
- **Demo:**
  - synthetic scanned and typed documents generated by `tools/make_demo_documents.py`;
  - the seed attaches them through the real intake path;
  - a duplicate-registration scenario (DEMO-ICU-008);
  - refresh removes only demo documents and files.
- **Tests:** 107 in total (+27 record-hub tests, page matrix extended to 56 URLs). Browser check `tools/e2e_records_check.py` (24 steps).

## Fixed

- The legacy patient page showed "No known allergies" when allergies were simply not documented. It now says "Not documented".
- HTTP 500 when an alert or audit row had no responsible user (unsafe template filter argument). A safe `|person` filter replaces it in 30 places.
- The wrong-patient warning was missed when OCR garbled the "Patient ID" label. The identity check is now tolerant of this and also matches known patient IDs.
- Patients with documents could have been deleted along with their documents. Documents are now protected (`PROTECT`), with a clear message.
- Test runs could write to real storage or credential files. A settings-level guard now redirects them to temporary locations during `manage.py test`.

---

# Fix: intermittent alert sound (reported in Chrome)

**Causes found**

1. **Unlock race.** The first-click "unlock" played the warning sound element on mute. A notification arriving at the same moment played muted and was silent.
2. **One failure broke later sounds.** Restarting a playing sound (`pause()` + `currentTime=0` + `play()`) raised `AbortError`. That was misread as a broken file, so the code switched to a fallback that was not unlocked, and later sounds were silent.
3. **Multiple tabs.** "Already notified" was shared across tabs. A tab without sound enabled consumed the alert, so the tab with sound enabled stayed silent.

**Fix** (`static/js/icu_alerts.js`)

- Sounds are decoded once into Web Audio buffers, and each notification plays through a fresh source node. There is no pause, rewind or sharing, so plays cannot cut each other off.
- Any click or keypress unlocks audio without touching the sound files.
- An alert that arrives before the first click on a freshly loaded page is played on that click (within 30 s).
- A tab that cannot play sound shows the toast but leaves the alert for a tab that can. A cross-tab claim prevents double playback.
- Both sounds are louder: peak level 0.62 / 0.73, up from 0.39 / 0.50.
- New browser check `tools/e2e_sound_check.py` (6/6 passing) covers: two tabs, five consecutive alerts, back-to-back sounds, and an alert before the first click.

**Follow-up**

- Our own JS and CSS links carry a version (`?v=`) that changes with the files, so a browser cannot keep running an old script.
- Each alert pop-up states what happened to its sound: played, waiting for a click, muted, or blocked by the browser.
- Settings has a "Show sound diagnostics" panel with a Copy button.

# Fix: remaining silent or late alerts, and exposed key (2026-12-29)

**Sound**

- A breach that returned after a recovery was treated as a repeat and stayed silent. It now re-opens the alert and notifies again (new event "Breach returned after recovery", migration `alerts 0003`, no table change).
- The poll timer moved to a Web Worker so that background-tab throttling cannot delay sounds.
- Audio is unlocked as soon as the browser allows it, instead of always waiting for a click on each page.
- The pattern plays twice after a short lead-in, so an output waking from sleep does not swallow it.
- A pop-up now also appears when another CarePulse tab plays the sound.
- Saving another reading for an alert that is already active says that no new sound is played.
- Checked in Google Chrome 159 with sound measured at the Windows audio output. Not checked: a genuinely hidden tab, Bluetooth or HDMI outputs, and a person listening.

**Security**

- The `SECRET_KEY` shown in the setup guides was replaced in the local `.env` and removed from the guides. The old value remains in the Git history and must not be used again.
- The application no longer starts with a built-in fallback key when `SECRET_KEY` is missing.

**Tools**

- Browser checks accept `CAREPULSE_BASE` (address) and `CAREPULSE_BROWSER` (`msedge` or `chrome`).
