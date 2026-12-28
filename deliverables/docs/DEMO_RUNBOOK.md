# CarePulse live demonstration runbook

Say once: **"All patients, documents and equipment shown are fictional demonstration data. Monitoring readings are entered by staff or simulated - no bedside device is connected. Thresholds are demonstration values, not clinically validated."**

## Prepare (no more than 25 minutes before)

```powershell
cd "$HOME\OneDrive\Desktop\Projects\Major Project(EY)\Main(I.C.U) Project\hospital_icu_management"
.\venv\Scripts\Activate.ps1
cd .\hospital_icu_management
python manage.py seed_icu_demo --refresh --with-demo-users
python manage.py runserver 127.0.0.1:8000
```

- Open <http://127.0.0.1:8000/login/> in Edge or Chrome at 100 % zoom. Passwords for `demo_admin`, `demo_doctor` and `demo_nurse` are in `hospital_icu_management\demo_credentials.local.txt`.
- The refresh resets only `DEMO-*` records: patients, readings, alerts, documents (including their private files), admissions, demo prescriptions and plans, duplicate flags and equipment. It re-runs real local OCR on the demo scans.
- Keep `hospital_icu_management\records\demo_documents\kavya_lab_report_for_live_upload.png` ready in File Explorer for the live upload.
- Set laptop volume to about 60 % and check the output device.

## Sequence (about 7 minutes) with expected results

### 1 · Fragmented records → one patient hub (nurse, about 3 min)

Sign in as `demo_nurse` (role **Nurse**). Click **Enable sound** and confirm you hear the tone.

| # | Action | Expected |
|---|---|---|
| 1 | Nurse dashboard | Alerts awaiting acknowledgment, observations due, and **Documents awaiting clinical review** (Rohan's blood tests). |
| 2 | Sidebar **Patient records**, search `Rohan Demo` | **Two** "Rohan Demo" records (DEMO-ICU-002 and DEMO-ICU-008) with ID, DOB and gender, marked *Same name* and *Possible duplicate*. Nothing is merged. |
| 3 | **Open record** on DEMO-ICU-002 | One profile combining several sources:<br>• allergy *Penicillin (skin rash)*, sourced to the confirmed discharge summary from a fictional rural hospital;<br>• confirmed diagnosis;<br>• prescriptions and treatment plan;<br>• active alerts;<br>• documents;<br>• the latest timeline events. |
| 4 | Click **Flag for review** next to the duplicate | "Flagged for administrator review. Records were NOT merged." |
| 5 | Open **Meera Demo** (DEMO-ICU-001) | Allergies show **"Not documented - this does not mean no known allergies"**. Her confirmed prescription (from a text document) lists her medicines. |
| 6 | **Upload document** → search `DEMO-ICU-003` → pick Kavya → choose `kavya_lab_report_for_live_upload.png` → tick identity → **Upload & extract text** | In 1-2 s: *"OCR text extracted"*. The identity check shows *"contains this patient's ID"*. Suggested lab lines are labelled *unverified*. The form is pre-filled from them. |
| 7 | Point at the OCR text | Realistic OCR errors (e.g. *Potassium 34* for 3.4, *mmollL*). **Correct them** in "Laboratory results" against the original image on the left. |
| 8 | Click **Confirm** without ticking the check box | Refused. Then tick *"I have checked every value…"* and confirm → *Confirmed by staff*. |
| 9 | (Optional) Upload the same file to **Meera** | **Red identity warning**: the document mentions DEMO-ICU-003. **Reject** it with the note "wrong patient"; it is kept for audit. |
| 10 | **Documents**, search `lactate` | Kavya's report is found by its content. |

### 2 · Deterioration → explained alert → response (nurse, about 2 min)

| # | Action | Expected |
|---|---|---|
| 11 | Sidebar **ICU command centre**, then click **Critical** | Only Rohan is shown. Each status has an icon and text, not colour alone. |
| 12 | Open **Meera Demo** monitoring and enter HR `118`, SpO₂ `87`, then **Save & evaluate** | Status **Critical** with reasons and limits. The **high-priority sound** plays once and a toast appears. |
| 13 | **Acknowledge**, then press F5 | It persists and no sound replays. |
| 14 | **Deterioration timeline** button | Abnormal reading → alert created → escalated → acknowledged by Demo Nurse, each with timestamp and source. |
| 15 | **Shift handover** | Summary built from records. Add a note, then **Prepare & sign handover**. |

### 3 · Doctor and administrator (about 2 min)

| # | Action | Expected |
|---|---|---|
| 16 | Log out, then sign in as `demo_doctor` → open the handover → **I have received this handover** | Receipt is recorded with the doctor's name and time. |
| 17 | Doctor dashboard | Abnormal readings with explanations, live alerts, the record search panel, the review queue, and own plans and prescriptions. |
| 18 | Sidebar **Response tracker** | Measured times to acknowledge and resolve, compared with **demonstration targets**, plus an overdue list and a daily chart. |
| 19 | Log out, then sign in as `demo_admin` | **Operations overview** with real counts:<br>• bed occupancy "Not configured";<br>• document oversight (pending, confirmed, needs manual entry);<br>• response versus targets;<br>• equipment and maintenance;<br>• admissions and discharges. |
| 20 | **Duplicate review** → "Same patient (record finding, no merge)" | The finding is recorded and both records remain. |
| 21 | **Record access audit** | Who viewed, uploaded, opened, confirmed and rejected which record, and when. |
| 22 | Open Kavya's confirmed document | Read-only for the administrator. Admins cannot confirm clinical content. |

Close with: *observation → explainable warning → staff response → auditable history → operational visibility, on one patient record.*

## Recovery

| Symptom | Fix |
|---|---|
| Upload says "OCR unavailable" | Windows OCR is not available on this machine. Enter values manually; the document is still stored and searchable. |
| Upload rejected | The file type or content is not allowed. Use the provided demo PNG, PDF or TXT. |
| No sound | Click **Enable sound** and check the output device. Visual toasts and badges work regardless. |
| Meera is **Stale** | Run `python manage.py seed_icu_demo --refresh`, then reload. |
| Rehearsal left extra data | Run `python manage.py seed_icu_demo --refresh`. It resets demo records only. |
| "Access restricted" | You are signed in with the wrong role for that page. |

## Manual checks still pending (presentation laptop)

- [ ] Warning and high-priority sounds are **audible** and clearly different. (Browser playback is verified automatically; speaker output is not.)
- [ ] The live OCR upload works on the presentation laptop. It uses Windows' built-in OCR; check that **English** is installed under Windows Settings → Language.

**Port already in use?** If another program uses port 8000, run `python manage.py runserver 127.0.0.1:8123` and open `http://127.0.0.1:8123`.
