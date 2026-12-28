# Windows setup and launch

All commands are PowerShell, run from the repository folder:

```powershell
cd "$HOME\OneDrive\Desktop\Projects\Major Project(EY)\Main(I.C.U) Project\hospital_icu_management"
```

## 1. Prerequisites (already present on this machine)

- Python 3.13 with the project virtual environment at `.\venv` (Django 6.0.3, DRF, mysqlclient …)
- MySQL Server 8.0 running locally, database credentials in `.\.env` (not committed, not changed)
- Microsoft Edge (only for the optional automated browser check)

No new Python packages are required by the application.

## 2. Activate the environment and check the project

```powershell
.\venv\Scripts\Activate.ps1
cd .\hospital_icu_management
python manage.py check
python manage.py showmigrations alerts patients vitals
```

Expected: `System check identified no issues`, and `[X]` for `alerts 0002`, `patients 0007`, `vitals 0001`
(these were applied on 2026-10-13; on another machine run `python manage.py migrate`).

## 3. Load / refresh the fictional demo data

```powershell
python manage.py seed_icu_demo --with-demo-users   # first time: 7 DEMO-ICU-* patients + demo_admin/demo_doctor/demo_nurse
python manage.py seed_icu_demo --refresh           # before every demo: re-anchors demo data to "now"
```

- Only patients whose ID starts with `DEMO-ICU-` are created or changed. Nothing else is touched.
- Demo account passwords are written to `..\demo_credentials.local.txt` (git-ignored; never printed).
  To choose the password yourself, set it before the first run: `$env:ICU_DEMO_PASSWORD = "<your password>"`.
- Run `--refresh` no more than ~25 minutes before presenting: the stable patient becomes "stale"
  after 30 minutes without a new observation (that is the stale-data feature working).

## 4. Start the server

```powershell
python manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/login/> and sign in as `demo_admin` (role **Administrator**), `demo_doctor` (**Doctor**) or `demo_nurse` (**Nurse**).
Optional: add `ICU_BED_CAPACITY=<number of staffed beds>` to `.env` to show bed occupancy (otherwise reported as "Not configured").
All CSS/JS (Bootstrap, icons, Chart.js) and both alert sounds are served locally — no internet needed.

## 5. Run the automated checks

```powershell
python manage.py test --noinput        # 107 tests, isolated database test_hospital_icu_db (created + dropped)
```

Optional browser end-to-end check (server must be running; uses the separate tools environment):

```powershell
cd ..
..\tools_venv\Scripts\python.exe tools\e2e_roles_check.py --out deliverables\verification   # 39 checks, 3 roles
cd .\hospital_icu_management; python manage.py seed_icu_demo --refresh; cd ..                 # reset demo
..\tools_venv\Scripts\python.exe tools\e2e_demo_check.py --out deliverables\verification    # 17 checks, sound workflow
cd .\hospital_icu_management; python manage.py seed_icu_demo --refresh   # reset demo afterwards
```

To recreate the tools environment: `py -3.13 -m venv ..\tools_venv` then
`..\tools_venv\Scripts\python.exe -m pip install -r tools\requirements-tools.txt`.

## 6. Regenerate assets (optional)

```powershell
python manage.py generate_alert_sounds    # rewrites static/audio/icu_alert.wav + icu_alert_critical.wav
cd ..\deliverables\presentation
..\..\..\tools_venv\Scripts\python.exe build_deck.py --team "Your Team Name"
```

## 7. Recovery

| Problem | Fix |
|---|---|
| Demo looks wrong / many test alerts | `python manage.py seed_icu_demo --refresh` |
| Port 8000 busy | `python manage.py runserver 127.0.0.1:8001` |
| MySQL not running | Start "MySQL80" in Windows Services, then retry |
| Need to undo the schema changes | `python manage.py migrate alerts 0001`, `migrate patients 0006`, `migrate vitals zero` (drops only the new columns/tables) |
| Need the pre-upgrade database | Full dump at `..\backups\pre_upgrade_20261013_140030\mysqldump_full.sql` (restore with `mysql -u <user> -p < file`) |
| Need the pre-upgrade code | Original code = commit `1d70b1d` on `main` (also zipped at `..\backups\pre_upgrade_20261013_140030\source_HEAD.zip`). The upgrade is **uncommitted** on branch `icu-monitoring-upgrade`: commit it first, then `git checkout main` to switch back. |

## 8. CarePulse record hub specifics

- **Documents** are stored in `..\private_media\` (git-ignored, never served publicly). Back this folder up together with the database.
- **OCR** uses the Windows built-in engine through `records\ocr\windows_ocr.ps1`. No installation is needed on Windows 10/11 with an English language pack. Disable it with `CAREPULSE_OCR_ENABLED=0` in `.env`; uploads then use manual entry.
- **Upload size limit:** `CAREPULSE_MAX_UPLOAD_MB` (default 10).
- **Alert-response demonstration targets** are `CAREPULSE_ALERT_TARGETS` in `settings.py`.
- **Regenerating the synthetic demo documents** (optional; needs the tools environment):
  `..\tools_venv\Scripts\python.exe tools\make_demo_documents.py`
- **Record-hub browser check:**
  `..\tools_venv\Scripts\python.exe tools\e2e_records_check.py --out deliverables\verification`
  Afterwards run `seed_icu_demo --refresh`.

**Port already in use?** If another program uses port 8000, run `python manage.py runserver 127.0.0.1:8123` and open `http://127.0.0.1:8123`.
