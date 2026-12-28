"""Browser verification of the three staff roles + the monitoring/alert/sound workflow.

Drives the installed Microsoft Edge (Playwright, channel="msedge") against the running dev server.
Writes only to fictional DEMO-ICU-* patients. Reset afterwards with
`python manage.py seed_icu_demo --refresh`.

    ..\\tools_venv\\Scripts\\python.exe tools\\e2e_roles_check.py --out deliverables\\verification

"played" below means HTMLMediaElement.play() (or the Web Audio fallback) succeeded in the browser.
It does NOT prove that sound left the speakers - that needs a person listening.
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
results = []
# Simulate a browser that blocks audio: Web Audio cannot resume and media elements refuse to play.
BLOCK_AUDIO_JS = """() => {
    const c = ICUAlerts.audioContext(); if (c) { c.suspend(); }
    if (window.AudioContext) { AudioContext.prototype.resume = function () { return Promise.reject(new DOMException('blocked for test', 'NotAllowedError')); }; }
    HTMLMediaElement.prototype.play = function () { return Promise.reject(new DOMException('blocked for test', 'NotAllowedError')); };
}"""


def check(name, ok, detail=''):
    results.append({'step': name, 'result': 'PASS' if ok else 'FAIL', 'detail': detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ''))
    return ok


def creds(username):
    for line in (ROOT / 'demo_credentials.local.txt').read_text(encoding='utf-8').splitlines():
        if line.startswith(username + ' :'):
            return line.split(':', 1)[1].strip()
    raise SystemExit('demo credentials not found - run: python manage.py seed_icu_demo --with-demo-users')


def login(page, username, role):
    page.goto(BASE + '/logout/')
    page.goto(BASE + '/login/')
    page.fill('#id_username', username)
    page.fill('#id_password', creds(username))
    page.select_option('#id_role', role)
    page.click('button[type="submit"]')
    page.wait_for_load_state('networkidle')


def notify_log(page):
    return page.evaluate("() => (window.ICUAlerts ? ICUAlerts.state.log : []).filter(e => e.type === 'notify')")


def wait_notify(page, count, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        log = notify_log(page)
        if len(log) >= count and all(('played' in e and (e['played'] or 'reason' in e or 'error' in e)) for e in log[:count]):
            time.sleep(0.4)
            return notify_log(page)
        time.sleep(0.25)
    return notify_log(page)


def status_of(page, url):
    # Probe outside the page (shares the session cookie) so deliberate 403s do not pollute the console.
    return page.context.request.get(BASE + url, max_redirects=0).status


def submit_obs(page, **vals):
    page.fill('#obs-form [name="heart_rate"]', '')
    for name, v in vals.items():
        page.fill(f'#obs-form [name="{name}"]', str(v))
    page.click('#obs-submit')
    page.wait_for_selector('#obs-result .alert', timeout=10000)
    return page.inner_text('#obs-result')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--headed', action='store_true')
    args = ap.parse_args()
    out = Path(args.out)
    shots = out / 'screenshots_roles'
    shots.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('CAREPULSE_BROWSER', 'msedge'), headless=not args.headed)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1.25)
        page = ctx.new_page()
        errors, http_failures = [], []
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'blocked for test' not in m.text
                and 'Failed to load resource' not in m.text else None)
        page.on('pageerror', lambda e: errors.append(str(e)))
        # Expected failures: the deliberately missing sound file and the deliberate 400/409 submissions.
        page.on('response', lambda r: http_failures.append(f'{r.status} {r.url}') if r.status >= 400
                and 'does-not-exist.wav' not in r.url and '/observations/' not in r.url else None)

        # ------------------------------------------------------------ login page
        page.goto(BASE + '/login/')
        page.screenshot(path=str(shots / '00_login.png'))
        check('A0 login page renders with role selector', page.is_visible('#id_role'))

        # ------------------------------------------------------------ administrator
        login(page, 'demo_admin', 'admin')
        ok = 'ICU operations overview' in page.inner_text('h2')
        api = page.evaluate("() => fetch('/monitoring/api/dashboard/').then(r => r.json())")
        kpi = page.inner_text('[data-kpi="admitted"]')
        check('A1 administrator lands on operations overview', ok, page.url)
        check('A2 admitted count matches database API', kpi == str(api['counts']['admitted']), f"kpi={kpi} api={api['counts']['admitted']}")
        check('A3 bed occupancy honestly reported as not configured', 'Not configured' in page.content())
        page.click('text=Last 30 days')
        page.wait_for_load_state('networkidle')
        check('A4 date-range filter works', 'days=30' in page.url and 'Last 30 days' in page.inner_text('.icu-subtitle'))
        time.sleep(1)
        page.screenshot(path=str(shots / '01_admin_overview.png'), full_page=True)
        nav = page.inner_text('nav.sidebar')
        check('A5 admin menu has staff/equipment/audit, no prescriptions', all(x in nav for x in ('Staff', 'Equipment', 'Alert audit log', 'Record access audit', 'Duplicate review')) and 'Prescriptions' not in nav)
        page.goto(BASE + '/monitoring/audit/')
        check('A6 audit log shows recorded alert events', page.locator('tbody tr').count() > 1, f"rows={page.locator('tbody tr').count()}")
        page.screenshot(path=str(shots / '02_admin_audit_log.png'))
        page.goto(BASE + '/staff/')
        check('A7 staff management + approval section visible to admin', page.is_visible('#pending'))
        s1 = status_of(page, '/doctor/prescriptions/create/')
        s2 = status_of(page, '/monitoring/api/patients/1/observations/')
        check('A8 admin is refused clinical actions (server-side)', s1 == 403, f'prescription create -> {s1}')

        # ------------------------------------------------------------ doctor
        login(page, 'demo_doctor', 'doctor')
        check('D1 doctor lands on doctor dashboard', 'Doctor dashboard' in page.inner_text('h2'))
        review = page.inner_text('main')
        check('D2 abnormal readings listed with explanations', 'below the high-priority limit' in review and 'Worsening trend' in review)
        page.wait_for_selector('[data-alert-list] .alert-row', timeout=10000)
        check('D3 live active-alerts panel populated', page.locator('[data-alert-list] .alert-row').count() >= 3)
        time.sleep(1)
        page.screenshot(path=str(shots / '03_doctor_dashboard.png'), full_page=True)
        page.click('text=New prescription')
        page.wait_for_load_state('networkidle')
        check('D4 doctor can open prescription form', page.url.endswith('/doctor/prescriptions/create/') and page.is_visible('form'))
        check('D5 doctor refused staff management (server-side)', status_of(page, '/staff/create/') == 403)
        data = page.evaluate("() => fetch('/monitoring/api/dashboard/').then(r => r.json())")
        by = {x['code']: x for x in data['patients']}
        page.goto(f"{BASE}/monitoring/patients/{by['DEMO-ICU-003']['id']}/")
        page.wait_for_selector('#vital-cards .vital-card')
        banner = page.inner_text('#mon-banner')
        check('D6 trend explanation on patient page', 'Worsening trend' in banner and 'rose from' in banner, banner.splitlines()[0])
        time.sleep(1)
        page.screenshot(path=str(shots / '04_doctor_patient_trend.png'))
        page.goto(f"{BASE}/monitoring/patients/{by['DEMO-ICU-004']['id']}/")
        page.wait_for_selector('#vital-cards .vital-card')
        check('D7 stale data shown as stale, never normal', 'Stale data' in page.inner_text('#mon-banner') and 'last known, not current' in page.inner_text('#vital-cards'))

        # ------------------------------------------------------------ nurse + sound workflow
        login(page, 'demo_nurse', 'nurse')
        check('N1 nurse lands on nurse dashboard', 'Nurse dashboard' in page.inner_text('h2'))
        page.wait_for_selector('[data-alert-list] .alert-row', timeout=10000)
        due = page.inner_text('main')
        check('N2 observations-due list shows stale and no-data patients', 'Arjun Demo' in due and 'Neha Demo' in due)
        time.sleep(6)
        check('N3 existing (seeded) alerts do not trigger sound on load', len(notify_log(page)) == 0)
        page.click('#sound-enable')
        time.sleep(1.2)
        unlock = page.evaluate("() => ICUAlerts.state.log.filter(e => e.type === 'unlock')")
        check('N4 Enable sound (user click) unlocks audio and plays test tone', bool(unlock) and unlock[-1]['played'], json.dumps(unlock))
        page.screenshot(path=str(shots / '05_nurse_dashboard.png'), full_page=True)

        # acknowledge + resolve Priya from the dashboard panel
        priya_row = page.locator('[data-alert-list] .alert-row', has_text='Priya Demo').first
        priya_id = priya_row.get_attribute('data-alert-id')
        priya_row.locator('[data-act="acknowledge"]').click()
        page.wait_for_selector('[data-alert-status] .alert-success', timeout=8000)
        msg = page.inner_text('[data-alert-status]')
        check('N5 acknowledge from dashboard shows confirmation', f'#{priya_id} acknowledged' in msg, msg)
        st = page.evaluate(f"() => fetch('/monitoring/api/alerts/feed/').then(r => r.json()).then(j => (j.alerts.find(a => a.id == {priya_id}) || {{}}).state)")
        check('N6 acknowledgment persisted server-side', st == 'acknowledged', st)
        page.goto(f"{BASE}/monitoring/patients/{by['DEMO-ICU-006']['id']}/")
        page.wait_for_selector(f'#pt-alerts [data-alert-id="{priya_id}"]')
        page.click(f'#pt-alerts [data-act="resolve"][data-id="{priya_id}"]')
        page.wait_for_function(f"() => !document.querySelector('#pt-alerts [data-act=\"resolve\"][data-id=\"{priya_id}\"]')", timeout=8000)
        page.reload()
        page.wait_for_selector(f'#pt-alerts [data-alert-id="{priya_id}"]')
        row = page.inner_text(f'#pt-alerts [data-alert-id="{priya_id}"]')
        types = page.evaluate(f"() => fetch(location.pathname.replace('/monitoring/patients/', '/monitoring/api/patients/'))"
                              f".then(r => r.json()).then(j => j.alerts.find(a => a.id == {priya_id}).events.map(e => e.type))")
        check('N7 resolve persists after reload with full history', 'Resolved' in row and types[0] == 'created'
              and types[-2:] == ['acknowledged', 'resolved'] and 'condition_cleared' in types, ' > '.join(types))

        # new warning -> escalation on Meera
        page.goto(f"{BASE}/monitoring/patients/{by['DEMO-ICU-001']['id']}/")
        page.wait_for_selector('#vital-cards .vital-card')
        page.click('body')  # user gesture re-unlocks audio on this page (preference persisted)
        time.sleep(0.8)
        submit_obs(page, heart_rate=104, oxygen_saturation=92, blood_pressure_systolic=118, blood_pressure_diastolic=76, temperature=37.4)
        log = wait_notify(page, 1)
        check('N8 new WARNING alert -> warning sound once', len(log) == 1 and log[0]['severity'] == 'warning' and log[0]['played'], json.dumps(log))
        submit_obs(page, heart_rate=118, oxygen_saturation=87, blood_pressure_systolic=112, blood_pressure_diastolic=72, temperature=37.6)
        log = wait_notify(page, 2)
        check('N9 escalation -> HIGH-PRIORITY sound', len(log) == 2 and log[1]['severity'] == 'critical' and log[1]['played'], json.dumps(log[-1:]))
        banner = page.inner_text('#mon-banner')
        check('N10 status + explanation + threshold shown', 'Critical' in banner and 'SpO2 87 % is below the high-priority limit (< 90 %)' in banner)
        time.sleep(1)
        page.screenshot(path=str(shots / '06_nurse_patient_critical.png'))
        time.sleep(11)
        n_poll = len(notify_log(page))
        page.reload(); page.wait_for_selector('#vital-cards .vital-card'); time.sleep(6)
        check('N11 polling and reload do not replay sound', n_poll == 2 and len(notify_log(page)) == 0, f'after polling={n_poll}, after reload={len(notify_log(page))}')

        # duplicate submissions (two simultaneous identical POSTs)
        codes = page.evaluate("""async () => {
            const tok = document.cookie.match(/csrftoken=([^;]+)/)[1];
            const body = JSON.stringify({heart_rate: '99', oxygen_saturation: '95'});
            const opts = {method: 'POST', credentials: 'same-origin', body,
                          headers: {'Content-Type': 'application/json', 'X-CSRFToken': tok, 'X-Requested-With': 'XMLHttpRequest'}};
            const url = location.pathname.replace('/monitoring/patients/', '/monitoring/api/patients/') + 'observations/';
            const rs = await Promise.all([fetch(url, opts), fetch(url, opts)]);
            return rs.map(r => r.status).sort();
        }""")
        check('N12 duplicate simultaneous submission saved once (201 + 409)', codes == [201, 409], str(codes))
        page.click('body'); time.sleep(0.5)
        submit_obs(page, heart_rate=90)
        res = submit_obs(page, heart_rate=90)
        check('N13 duplicate via the form is explained to the user', 'already saved' in res, res.strip()[:90])

        # invalid input
        res = submit_obs(page, heart_rate=400, blood_pressure_systolic=80, blood_pressure_diastolic=95)
        errs = page.inner_text('#obs-form')
        check('N14 invalid readings rejected with field messages', 'Nothing was saved' in res and 'outside the plausible range' in errs and 'Diastolic BP must be lower' in errs)

        # mute
        page.reload(); page.wait_for_selector('#vital-cards'); page.click('body'); time.sleep(0.8)
        page.click('#sound-mute')
        submit_obs(page, temperature=39.4)
        log = wait_notify(page, 1)
        toast = page.is_visible('.icu-toast.sv-critical')
        check('N15 mute suppresses sound, visual toast still shown', len(log) == 1 and not log[0]['played'] and log[0].get('reason') == 'muted' and toast)
        page.click('#sound-mute')
        check('N16 unmute restores sound', page.inner_text('#sound-status') == 'Sound on')

        # missing audio file -> synthesized fallback
        page.evaluate("() => ICUAlerts.loadSound('critical', '/static/audio/does-not-exist.wav')")
        submit_obs(page, heart_rate=136)
        log = wait_notify(page, 2)
        last = log[-1] if log else {}
        check('N17 missing sound file -> synthesized fallback tone', last.get('played') and last.get('via') == 'synth', json.dumps(last))

        # browser blocks playback -> message, visual alert remains (restore the real file first)
        page.evaluate("() => ICUAlerts.loadSound('critical', document.getElementById('icu-alert-config').dataset.soundCritical)")
        page.evaluate(BLOCK_AUDIO_JS)
        submit_obs(page, blood_pressure_systolic=185, blood_pressure_diastolic=95)
        log = wait_notify(page, 3)
        last = log[-1] if log else {}
        check('N18 blocked playback -> message shown, visual alert kept',
              (not last.get('played')) and page.is_visible('#sound-msg') and 'Systolic BP 185' in page.inner_text('#icu-toasts'), json.dumps(last))

        # alert page + discharge
        page.goto(BASE + '/alerts/')
        check('N19 alert history page lists reasons and states', 'below the high-priority limit' in page.inner_text('main'))
        page.screenshot(path=str(shots / '07_alerts_page.png'))
        page.goto(f"{BASE}/monitoring/patients/{by['DEMO-ICU-001']['id']}/")
        page.once('dialog', lambda d: d.accept())
        page.click('button:has-text("Discharge")')
        page.wait_for_load_state('networkidle')
        msg = page.inner_text('main')
        check('N20 discharge closes open alerts with audit note', 'discharged from the ICU' in msg and 'Not marked as admitted' in msg)

        # access control from the browser
        check('N21 nurse refused admin pages (server-side)', status_of(page, '/monitoring/audit/') == 403 and status_of(page, '/staff/create/') == 403)
        check('N22 no JavaScript errors in the console', not errors, '; '.join(errors[:3]))
        check('N23 no unexpected failed HTTP requests', not http_failures, '; '.join(http_failures[:3]))
        browser.close()

    (out / 'e2e_roles_results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    failed = [r for r in results if r['result'] == 'FAIL']
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
