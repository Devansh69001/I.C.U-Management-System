# Verification report - CarePulse iteration (2026-10-13)

**Environment:** Windows 11, Python 3.13.7, Django 6.0.3, MySQL 8.0.40, Microsoft Edge (Playwright, headless), Windows built-in OCR engine (`Windows.Media.Ocr`, en-US).

**Evidence:**
- `deliverables/verification/django_checks_and_tests.txt`
- `e2e_records_results.json`
- `e2e_roles_results.json`
- `e2e_results.json`
- the folders `screenshots_records/`, `screenshots_roles/` and `screenshots/`

**Isolation:**
- Automated tests run in `test_hospital_icu_db`, which is created and dropped for each run.
- When running `manage.py test`, document storage and demo credentials are redirected to temporary locations by `settings.py`, and OCR is off unless a test enables it.
- Browser checks write only to `DEMO-*` records. Demo data was reset after each run.

## Automated tests: **107 / 107 passed** (`python manage.py test --noinput`)

| File | Tests | Covers |
|---|---|---|
| `monitoring/tests/test_engine.py` | 21 | validation, thresholds, stale/no-data, trends, configuration |
| `monitoring/tests/test_workflow.py` | 14 | persistence, de-duplication, escalation, acknowledge/resolve, condition cleared, back-dated entries, no side effects |
| `monitoring/tests/test_api.py` | 16 | authentication (401), CSRF, field errors, feed read-only, alert actions, dashboard counts, simulator POST-only, audio assets, seed |
| `monitoring/tests/test_pages.py` | 6 | **permission matrix: 56 page URLs × admin/doctor/nurse**, superuser = admin, no-profile user gets 403, login required, no missing template fields |
| `monitoring/tests/test_roles.py` | 23 | login/redirect, registration abuse, ownership, delete permissions, API writes admin-only, discharge, admin metrics, duplicate submission, history integrity, demo isolation |
| `records/tests/test_records.py` | 27 | see below |

`records/tests/test_records.py` covers:
- **upload validation:** valid types; exe-as-pdf, HTML, SVG, script-in-txt, NUL bytes, archives, empty and oversized files rejected;
- **suggestions:** literal spans only; no allergy line is not treated as "no allergies"; identity match, mismatch and name-only, including an OCR-garbled label; ambiguous dates flagged;
- **storage:** private, random filename, no public URL, nothing written for rejected uploads;
- **intake rules:** identity confirmation required; duplicate file detected; file endpoint protected (anonymous → login, no role → 403, `nosniff` and CSP headers, view audited);
- **confirmation:** needs a clinician *and* the "checked" box; appending is explicit and never replaces; admin can reject; rejected or unconfirmed content is excluded from the summary; patients with documents cannot be deleted; full-text document search works;
- **extraction:** mocked OCR success, low-quality and failure paths, plus a **real Windows OCR test on the demo scanned PDF (ran and passed on this machine)**;
- **search and duplicates:** by ID, name, phone and DOB; same-name flag; duplicate flag is order-independent and needs admin review; no merge;
- **profile:** "Not documented" shown and view audited;
- **timeline:** links abnormal reading → alert → acknowledgment with actor, ordered, filterable;
- **handover:** built from records; admin cannot prepare; the preparer cannot receive; receipt by another clinician;
- **response timing:** against demonstration targets, including a regression for rows with no responsible user;
- **seed:** demo documents and duplicate scenario isolated; refresh removes old demo files; the real document stays untouched.

Also: `manage.py check` reports no issues, and `makemigrations --check` reports no changes.

## Browser checks (Edge, real UI)

| Suite | Result | Highlights |
|---|---|---|
| `tools/e2e_records_check.py` | **24 / 24** | Search shows both "Rohan Demo" records with warnings. Profile shows the sourced allergy, diagnoses, documents and timeline. Duplicate is flagged (no merge). "Not documented" is shown. **Live upload plus real local OCR in about 1.5 s.** Identity match works. Suggestions are unverified and pre-filled. Confirmation is refused until the box is checked, then confirmed. File served with `nosniff`. **Wrong-patient upload produces a mismatch warning**, then it is rejected. Full-text search works. Deterioration timeline works. Handover is prepared by the nurse and received by the doctor. Command-centre critical filter works. Response tracker renders. Admin overview shows the new metrics. Duplicate review records a finding without merging. Record audit shows all actions. Admin sees confirmed content read-only. No JavaScript or 5xx errors. |
| `tools/e2e_roles_check.py` | **39 / 39** | Three roles, server-side refusals, alert lifecycle, sound once per new or escalated alert, no replay, duplicate POST returns 201 then 409, mute, missing file falls back to a synthesized tone, blocked audio shows a message, discharge. |
| `tools/e2e_demo_check.py` | **17 / 17** | Original sound and acknowledgment workflow. |

### Defects found by these checks and fixed

| Defect | Fix | Regression test |
|---|---|---|
| HTTP 500 on the response tracker (and latent on the audit pages) when an alert or entry has no responsible user. Cause: a `x.get_full_name|default:x.username` filter argument raises when `x` is missing. | Replaced by a safe `|person` filter in 30 places. | Added |
| The wrong-patient warning was missed because OCR read "Patient ID:" as "Patient D:". | The label regex is now tolerant, and the check also looks for any **known** patient ID in the text. | Added |

## Live database

| Item | Before | After |
|---|---|---|
| Original patients / their readings / alerts | 3 / 2,520 / 0 | 3 / 2,520 / 0 |
| Migration applied | - | `records.0001_initial`: **creates 4 new tables only** (`records_medicaldocument`, `records_auditentry`, `records_duplicateflag`, `records_handover`); no existing table altered |

- **Backup before the change:** `..\backups\pre_carepulse_20261013_152415\`, containing `mysqldump_full.sql` (complete), a diff of uncommitted code, and an archive of untracked files. Earlier backups are still in `pre_upgrade_20261013_140030\`.
- **Demo data added:** one extra fictional duplicate patient (DEMO-ICU-008), 3 demo documents (with files in `private_media/`), and audit entries.

## Not verified

| Item | Status |
|---|---|
| Physical speaker output | Manual check pending |
| OCR on other machines, languages or handwriting | Not tested; tested only on this Windows 11 machine with typed, synthetic English documents |
| Multi-hospital isolation | **Not implemented** (plan only) |
| Chrome/Firefox, production deployment, load | Not tested |
