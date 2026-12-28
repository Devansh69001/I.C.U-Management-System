# CarePulse: Centralized Hospital Intelligence Platform

CarePulse is a Django and MySQL web application for intensive care units. It brings patient records, scanned documents, vital-sign monitoring, alerts and shift handover into one place, with a separate workspace for administrators, doctors and nurses.

![Doctor dashboard showing abnormal readings and active alerts for fictional demo patients](deliverables/verification/CarePulse_homepage.png)

> **Prototype for demonstration and evaluation.** CarePulse is not a certified medical device and is not clinically validated. Its alert limits are demonstration values. All patients shown here are fictional.

## Features

**ICU monitoring**
- Checks heart rate, SpO₂, blood pressure and temperature against configurable limits.
- Detects worsening trends over the last 2 hours, before a limit is crossed.
- Explains every alert in plain words: the measured value, the limit and the reason.
- Marks a patient's data as stale when there is no new reading for 30 minutes.

**Alerts**
- Pop-up and sound for each new, escalated or returning alert, with different sounds for warning and high priority.
- Acknowledge and resolve steps, recorded with the user and time.
- Response tracker that compares response times with demonstration targets.

**Patient records**
- Patient search, full profile and a single timeline of readings, alerts, documents and care.
- Upload of PDF, PNG, JPEG and TXT documents. Text is read on the local machine, and a clinician confirms it before it counts as verified.
- Warning when an uploaded document names a different patient.
- Flags for possible duplicate patients, reviewed by an administrator.
- Shift handover, prepared by one clinician and received by another.

**Access control**
- Permissions are enforced on the server for each role.
- New accounts stay inactive until an administrator approves them.
- Audit logs for alerts and record access.

| Role | Main tasks |
|---|---|
| Administrator | Operations overview, staff approval, equipment, duplicate review, audit logs |
| Doctor | Abnormal readings, alerts, prescriptions, treatment plans, document review |
| Nurse | Recording observations, alerts, admissions, document review, handover |

The full list is in the [permissions matrix](deliverables/docs/ROLE_PERMISSIONS.md).

## Screenshots

| Worsening trend | Document review with a wrong-patient warning |
|---|---|
| ![Patient page with a worsening vital-sign trend](deliverables/verification/screenshots_roles/04_doctor_patient_trend.png) | ![Uploaded lab report flagged because it names a different patient](deliverables/verification/screenshots_records/05_identity_mismatch.png) |

## Technology

- **Backend:** Python, Django, Django REST Framework, JWT authentication
- **Database:** MySQL 8
- **Frontend:** Django templates, Bootstrap 5, Chart.js and plain JavaScript, all served locally
- **Document text recognition:** the engine built into Windows 10 and 11

The monitoring engine uses transparent rules, not machine learning.

## Getting started

You need Python 3.12 or newer, MySQL 8 and Git. The project was developed on Windows 11 with Python 3.13, and the commands below are for PowerShell.

**1. Get the code and install the packages**

```powershell
git clone https://github.com/Devansh69001/I.C.U-Management-System.git
cd I.C.U-Management-System
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**2. Create the database** in MySQL

```sql
CREATE DATABASE hospital_icu_db CHARACTER SET utf8mb4;
```

**3. Create your settings file**

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Open `.env`, paste the generated value as `SECRET_KEY`, and enter your database user and password.

**4. Create the tables and load the demo data**

```powershell
cd hospital_icu_management
python manage.py migrate
python manage.py seed_icu_demo --with-demo-users
```

This creates fictional patients and the accounts `demo_admin`, `demo_doctor` and `demo_nurse`. Their passwords are saved in `demo_credentials.local.txt` in the repository folder, which Git ignores.

**5. Start the application**

```powershell
python manage.py runserver
```

Open <http://127.0.0.1:8000>. If port 8000 is in use, run `python manage.py runserver 8123` and open <http://127.0.0.1:8123>.

### Try an alert

1. Reset the demo data: `python manage.py seed_icu_demo --refresh`. This changes only the fictional demo records.
2. Sign in as `demo_nurse`, choose the Nurse role and click **Enable sound**.
3. Open **Meera Demo**, enter an SpO₂ of `87` and click **Save & evaluate**.

A high-priority alert appears with its explanation and sound.

## Tests

```powershell
python manage.py test
```

The 108 tests use a separate temporary database, so your data is not touched. Optional browser checks are in [`tools/`](tools).

## Project structure

```
hospital_icu_management/     Django project (manage.py is here)
├── monitoring/              Rule engine, dashboards, demo data
├── alerts/                  Alerts, their history and response
├── records/                 Documents, timeline, duplicates, handover
├── patients/  vitals/       Patients and vital-sign readings
├── doctor/  nurse/          Prescriptions, treatment plans, admissions
├── staff/  accounts/        Staff profiles, sign-in, permissions
├── equipment/  reports/     Equipment and reports
├── api/                     REST API
└── templates/  static/      Pages, scripts, styles and sounds
deliverables/                Documentation, screenshots and presentation
tools/                       Browser checks
```

The REST API is under `/api/` (patients, staff, prescriptions, admissions) and requires sign-in or a token from `/api/token/`.

## Documentation

- [Windows setup in detail](deliverables/docs/SETUP_WINDOWS.md)
- [Demonstration guide](deliverables/docs/DEMO_RUNBOOK.md)
- [Monitoring rules and alert limits](deliverables/docs/MONITORING_ENGINE.md)
- [Patient record hub](deliverables/docs/RECORD_HUB.md)
- [Changelog](deliverables/docs/CHANGELOG_ICU_UPGRADE.md)
- [Multi-hospital plan](deliverables/docs/MULTI_HOSPITAL_ARCHITECTURE.md) (not implemented)

The other Markdown files in this folder are notes from the first version and may not match the current code.

## Limitations

- Readings are typed in or simulated. No bedside devices are connected.
- It runs on Django's development server. Production deployment has not been tested.
- Document text recognition needs Windows and was tested with typed English text. Without it, text is entered by hand.
- There is no regulatory approval or compliance assessment.

See the [full list of limitations](deliverables/docs/LIMITATIONS.md).
