# CarePulse patient record hub: how it works

The code is in the `records` app: `models.py`, `files.py`, `extraction.py`, `ocr/windows_ocr.ps1`, `suggest.py`, `services.py`, `timeline.py`, `handover.py` and `views.py`.

## 1. Patient search and identity

- **Search:** `/records/` matches by internal patient ID, name tokens, phone number (6+ digits) or date of birth (`dd/mm/yyyy` or `yyyy-mm-dd`). Queries must be at least 2 characters. Search runs on the server only, there are no type-ahead suggestions, and login plus a staff role is required.
- **Identity details first:** every result shows patient ID, date of birth, age, gender, room and admission state before anyone opens a record or attaches a document.
- **Same-name warnings:** results that share a full name are marked "Same name as another result".
- **Possible duplicates** are detected on two signals: (a) the same name *and* date of birth, or (b) the same real phone number, where placeholders such as `0000000000` are ignored.
- **Human review:** staff flag a pair, then an administrator records "different patients" or "same patient (merge not performed)". **Records are never merged or deleted automatically.** A merge tool is not implemented.

## 2. Patient master profile (`/records/patients/<id>/`)

The profile brings together what is already stored:
- demographics, allergies, medical history and current medications from the patient record;
- monitoring status with its explanation;
- active alerts;
- admissions and discharges (from both the patient record and the nursing admission records);
- prescriptions and treatment plans;
- confirmed diagnoses, allergies and lab results from documents, each shown with its source document, reviewer and date;
- the document list and the latest timeline events.

**Missing is not negative.** A blank allergy field shows *"Not documented - this does not mean 'no known allergies'"*. The legacy patient page was changed to say the same. Unconfirmed OCR values are never shown on the profile.

## 3. Document intake (`/records/documents/upload/`)

1. Choose the patient (search, then the identity card), or register a new patient through the existing patient form.
2. Upload the file. Accepted formats are **PDF, PNG, JPEG and plain-text `.txt`**, up to 10 MB (`CAREPULSE_MAX_UPLOAD_MB`). The extension **and** the actual content (magic bytes) must match. Rejected uploads include:
   - executables, HTML, SVG and archives;
   - `.txt` files containing markup or script;
   - any file whose content does not match its extension.
3. You must tick *"I have checked that this document belongs to the patient shown above."*
4. The file is stored under a random name in **private storage** (`private_media/`, outside `static/` and `MEDIA_ROOT`). It has no public URL, is git-ignored and is protected from deletion while its patient exists.
   - It is streamed only by `/records/documents/<id>/file/`, which requires login and a staff role.
   - The response is sent with `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store` and a restrictive CSP (sandboxed for images and text).
   - Every open is audited.
5. **Text extraction:**
   - `.txt` files are read directly.
   - PDF, PNG and JPEG files go through **local OCR using the engine built into Windows 10/11** (`Windows.Media.Ocr`). Scanned PDFs are rendered page by page with `Windows.Data.Pdf`, up to 5 pages.
   - No third-party OCR package, no network and no new Python dependency are used.
   - If OCR is unavailable or fails, the document is still stored, the status reads "OCR unavailable / failed - manual entry", and staff enter the information manually.
   - Low-readability output is labelled "manual review required".
6. **Suggestions** are rule-based literal copies from the text, always labelled *unverified*:
   - document type with keyword evidence;
   - dates (day/month ambiguity is flagged);
   - lines under the "Diagnosis:", "Allergies:" and "Medications:" headings, plus `Tab./Cap./Inj.` lines;
   - lab-test lines;
   - an **identity check** comparing identifiers in the text with the selected patient. It warns on a mismatch, including another known patient's ID even when OCR garbled the label.
7. **Review** (`/records/documents/<id>/`) shows the original, the extracted text, the suggestions and a form pre-filled from them (clearly labelled as such).
   - A **doctor or nurse** must tick *"I have checked every value against the original"* to confirm.
   - Confirmed values are stored in separate fields. The original file, extracted text and suggestions are kept unchanged.
   - Appending confirmed allergies or diagnoses to the patient's master record is an **explicit checkbox**. It appends with a source label and never replaces.
   - **Reject** (any role, with a reason) keeps the file for audit but excludes it from the summary.
8. **Search:** confirmed and unconfirmed documents are findable through `/records/documents/` (full text of the extracted and confirmed fields, type, review status and extraction result) and through the patient's profile and timeline.

## 4. Timeline (`/records/patients/<id>/timeline/`)

The timeline is built from stored rows only:
- vital observations, with abnormal ones flagged against the configured limits;
- alert created, repeated, escalated, cleared, acknowledged and resolved events, with the responsible staff member;
- document uploads and reviews;
- prescriptions and treatment plans;
- admission records, admission and discharge dates;
- nursing notes.

Each event shows its own timestamp, source (manual entry, simulated monitor, synthetic demo, legacy record, OCR, human-confirmed) and reference (reading, alert or document number).

**Deterioration view** (`?cat=abnormal&cat=alert`) shows the chain: abnormal reading → alert → escalation → acknowledgment → resolution.

## 5. Shift handover (`/records/handover/`)

The live summary covers 8, 12 or 24 hours and contains:
- unresolved alerts;
- stale or missing observations;
- abnormal readings in the period;
- recorded staff actions (alert responses, prescriptions, plans, nursing notes, document reviews, admissions and discharges);
- pending items (unacknowledged alerts, documents awaiting review);
- the latest observations.

Each item cites its source record. Free-text tasks are not modelled. A doctor or nurse **prepares and signs** the handover, which freezes a snapshot. **A different clinician confirms receipt.** Both steps are audited.

## 6. Audit

- `/records/audit/` (admins) logs patient-record views, timeline views, uploads, extractions, file opens, confirmations, rejections, appends to patient records, duplicate flags and reviews, and handovers. Entries contain identifiers only, never clinical content.
- The alert lifecycle has its own audit log at `/monitoring/audit/`.

## 7. Permissions (server-side)

| Action | Admin | Doctor | Nurse |
|---|:-:|:-:|:-:|
| Search, profile, timeline, documents list, open original | ✔ | ✔ | ✔ |
| Upload document | ✔ | ✔ | ✔ |
| Confirm clinical content of a document | ✖ | ✔ | ✔ |
| Reject a document (with reason) | ✔ | ✔ | ✔ |
| Flag possible duplicate | ✔ | ✔ | ✔ |
| Review duplicate flags | ✔ | ✖ | ✖ |
| Record access audit | ✔ | ✖ | ✖ |
| Prepare / receive handover | ✖ | ✔ | ✔ |
| View handovers | ✔ | ✔ | ✔ |
| Alert response tracker | ✔ | ✔ | ✔ |

Accounts without a staff role get HTTP 403 on all of the above.
