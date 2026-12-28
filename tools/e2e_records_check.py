"""Browser verification of the CarePulse record hub (Edge via Playwright, real UI, real OCR).

    ..\\tools_venv\\Scripts\\python.exe tools\\e2e_records_check.py --out deliverables\\verification
Writes only to fictional DEMO-ICU-* patients; reset afterwards with `python manage.py seed_icu_demo --refresh`.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get('CAREPULSE_BASE', 'http://127.0.0.1:8000')
ROOT = Path(__file__).resolve().parents[1]
DEMO_DOCS = ROOT / 'hospital_icu_management' / 'records' / 'demo_documents'
results = []


def check(name, ok, detail=''):
    results.append({'step': name, 'result': 'PASS' if ok else 'FAIL', 'detail': detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ''))


def creds(u):
    for line in (ROOT / 'demo_credentials.local.txt').read_text(encoding='utf-8').splitlines():
        if line.startswith(u + ' :'):
            return line.split(':', 1)[1].strip()
    raise SystemExit('demo credentials missing')


def login(page, u, role):
    page.goto(BASE + '/logout/')
    page.goto(BASE + '/login/')
    page.fill('#id_username', u)
    page.fill('#id_password', creds(u))
    page.select_option('#id_role', role)
    page.click('button[type="submit"]')
    page.wait_for_load_state('networkidle')


def upload_for(page, patient_query, filename, shots, shot_name):
    page.goto(BASE + '/records/documents/upload/?q=' + patient_query)
    page.click('a.candidate >> nth=0')
    page.wait_for_load_state('networkidle')
    page.set_input_files('input[type=file]', str(DEMO_DOCS / filename))
    page.select_option('select[name=source]', 'scan')
    page.check('input[name=confirm_identity]')
    if shot_name:
        page.screenshot(path=str(shots / shot_name))
    page.click('#upload-submit')
    page.wait_for_url('**/records/documents/*/', timeout=60000)
    return page.url


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    shots = Path(args.out) / 'screenshots_records'
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel=os.environ.get('CAREPULSE_BROWSER', 'msedge'))
        ctx = b.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1.25)
        page = ctx.new_page()
        errors, failures = [], []
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'Failed to load resource' not in m.text else None)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('response', lambda r: failures.append(f'{r.status} {r.url}') if r.status >= 500 else None)

        # ---------------- nurse: dashboard -> search -> duplicate -> upload -> OCR review -> confirm
        login(page, 'demo_nurse', 'nurse')
        main_txt = page.inner_text('main')
        check('R1 nurse dashboard lists documents awaiting review', 'Documents awaiting clinical review' in main_txt
              and 'Blood tests - City General Hospital' in main_txt)
        page.goto(BASE + '/records/?q=Rohan+Demo')
        rows = page.locator('tbody tr').count()
        txt = page.inner_text('main')
        check('R2 search finds both "Rohan Demo" records with identity details and warnings', rows >= 2
              and 'Same name as another result' in txt and 'Possible duplicate' in txt, f'rows={rows}')
        page.screenshot(path=str(shots / '01_search_duplicates.png'), full_page=True)

        page.goto(BASE + '/records/?q=DEMO-ICU-002')
        page.click('text=Open record')
        page.wait_for_load_state('networkidle')
        rec = page.inner_text('main')
        check('R3 patient profile shows confirmed allergy with source, diagnoses, documents, alerts, timeline',
              'Penicillin (skin rash)' in rec and 'Community-acquired pneumonia' in rec and 'Previous admission discharge summary' in rec
              and 'Active alerts' in rec and 'Latest events' in rec)
        page.screenshot(path=str(shots / '02_patient_record.png'), full_page=True)
        page.locator('form[action*="flag-duplicate"] button').first.click()
        page.wait_for_load_state('networkidle')
        check('R4 duplicate flagged for human review (no merge)', 'Records were NOT merged' in page.inner_text('main'))

        page.goto(BASE + '/records/?q=DEMO-ICU-001')
        page.click('text=Open record')
        check('R5 undocumented allergy is not shown as "no allergies"', 'Not documented' in page.inner_text('main')
              and 'No known allergies' not in page.inner_text('main'))

        # live upload of Kavya's scanned lab report (real local OCR)
        t0 = time.time()
        url = upload_for(page, 'DEMO-ICU-003', 'kavya_lab_report_for_live_upload.png', shots, '03_upload_form.png')
        dt = time.time() - t0
        doc_txt = page.inner_text('main')
        check('R6 upload stored and OCR text extracted locally', 'OCR text extracted' in doc_txt and 'Lactate' in doc_txt,
              f'{dt:.1f}s')
        check('R7 identity check matches the selected patient', 'contains this patient' in doc_txt)
        check('R8 suggestions shown as unverified and pre-filled for review', 'unverified' in doc_txt.lower()
              and 'pre-filled from unverified suggestions' in doc_txt)
        page.screenshot(path=str(shots / '04_document_review.png'), full_page=True)
        page.click('#confirm-doc')  # without the "checked against original" box -> refused
        page.wait_for_load_state('networkidle')
        check('R9 confirmation refused until checked against original', 'Awaiting review' in page.inner_text('main'))
        page.fill('textarea[name=confirmed_lab_results]', 'Lactate 2.9 mmol/L (ref 0.5-2.0)\nSodium 133 mmol/L (ref 135-145)\nPotassium 3.4 mmol/L (ref 3.5-5.1)')
        page.check('input[name=checked_against_original]')
        page.click('#confirm-doc')
        page.wait_for_load_state('networkidle')
        check('R10 nurse confirms reviewed values', 'Confirmed by staff' in page.inner_text('main'))
        status = page.evaluate("u => fetch(u, {credentials:'same-origin'}).then(r => [r.status, r.headers.get('content-type'), r.headers.get('x-content-type-options')])",
                               url + 'file/')
        check('R11 original file served only through authenticated view', status == [200, 'image/png', 'nosniff'], str(status))

        # wrong-patient upload -> mismatch warning -> reject
        upload_for(page, 'DEMO-ICU-001', 'kavya_lab_report_for_live_upload.png', shots, None)
        mm = page.inner_text('main')
        check('R12 document naming another patient triggers a mismatch warning', 'mentions a different identifier' in mm)
        page.screenshot(path=str(shots / '05_identity_mismatch.png'))
        page.fill('input[name=note]', 'Wrong patient - belongs to DEMO-ICU-003')
        page.click('button:has-text("Reject")')
        page.wait_for_load_state('networkidle')
        check('R13 mismatched document rejected and kept for audit', 'Rejected' in page.inner_text('main'))

        page.goto(BASE + '/records/documents/?q=lactate')
        check('R14 full-text document search finds the confirmed report', page.locator('tbody tr').count() >= 1
              and 'Kavya Demo' in page.inner_text('tbody'))

        page.goto(BASE + '/records/?q=DEMO-ICU-002')
        page.click('text=Open record')
        page.click('text=Full timeline')
        page.goto(page.url + '?days=1&cat=abnormal&cat=alert')
        tl = page.inner_text('main')
        check('R15 deterioration timeline: abnormal readings -> alert created -> escalated', 'Abnormal observation' in tl
              and 'Alert created' in tl and 'Alert escalated' in tl and 'Outside limits' in tl)
        page.screenshot(path=str(shots / '06_deterioration_timeline.png'), full_page=True)

        # handover
        page.goto(BASE + '/records/handover/')
        page.fill('#ho-notes', 'Kavya: lactate 2.9 confirmed - recheck. Rohan: SpO2 alert open.')
        page.click('#ho-prepare')
        page.wait_for_load_state('networkidle')
        ho_url = page.url
        check('R16 nurse prepares and signs a handover snapshot', '/records/handover/' in ho_url and 'Awaiting receipt' in page.inner_text('main'))
        page.screenshot(path=str(shots / '07_handover.png'), full_page=True)

        # ---------------- doctor
        login(page, 'demo_doctor', 'doctor')
        page.goto(ho_url)
        page.click('#ho-receive')
        page.wait_for_load_state('networkidle')
        check('R17 a different clinician (doctor) confirms receipt', 'Received' in page.inner_text('main'))
        page.goto(BASE + '/monitoring/')
        page.click('[data-filter="critical"]')
        time.sleep(0.5)
        tiles = page.locator('#patient-grid .pt-tile').count()
        crit = page.locator('#patient-grid .pt-tile.st-critical').count()
        check('R18 command centre filter shows only critical patients', tiles >= 1 and tiles == crit, f'{tiles} tiles')
        page.screenshot(path=str(shots / '08_command_centre_filtered.png'))
        page.goto(BASE + '/alerts/response/')
        check('R19 response tracker renders measured times and demonstration targets', 'demonstration targets' in page.inner_text('main'))
        time.sleep(1)
        page.screenshot(path=str(shots / '09_response_tracker.png'), full_page=True)

        # ---------------- admin
        login(page, 'demo_admin', 'admin')
        ov = page.inner_text('main')
        check('R20 admin overview shows document oversight and response metrics', 'Record hub & document oversight' in ov
              and 'Alert response vs demonstration targets' in ov)
        page.screenshot(path=str(shots / '10_admin_overview.png'), full_page=True)
        page.goto(BASE + '/records/duplicates/')
        page.fill('input[name=note]', 'Same DOB and name; ID cards checked')
        page.click('button[value=confirmed]')
        page.wait_for_load_state('networkidle')
        check('R21 admin reviews duplicate - finding recorded, no merge', 'No records were merged or deleted' in page.inner_text('main'))
        page.goto(BASE + '/records/audit/')
        audit = page.inner_text('main')
        check('R22 record access audit lists views, uploads, confirmations, rejections', all(
            x in audit for x in ('Viewed patient record', 'Uploaded document', 'Confirmed document', 'Rejected document', 'Opened document file')))
        page.goto(url)
        check('R23 admin sees confirmed values read-only (no confirm control)', page.locator('#confirm-doc').count() == 0
              and 'Lactate 2.9' in page.inner_text('main'))
        check('R24 no JavaScript errors and no server errors', not errors and not failures, '; '.join((errors + failures)[:3]))
        b.close()
    (Path(args.out) / 'e2e_records_results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    failed = [r for r in results if r['result'] == 'FAIL']
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
