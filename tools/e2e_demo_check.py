"""End-to-end browser verification of the ICU monitoring + audible alert workflow.

Drives the locally installed Microsoft Edge (Playwright, channel="msedge") against the
running dev server. It is written to be safe: it only creates observations for the
fictional demo patient DEMO-ICU-001 and then you can reset everything with
`python manage.py seed_icu_demo --refresh`.

Usage (from the repository root, server running on 127.0.0.1:8000):
    ..\\tools_venv\\Scripts\\python.exe tools\\e2e_demo_check.py --out <dir> [--headed]

Credentials are read from demo_credentials.local.txt (written by
`seed_icu_demo --with-demo-users`) and are never printed.

What it verifies (each step prints PASS/FAIL):
  1  login as demo_nurse                      9  mute suppresses sound, visual toast still shown
  2  dashboard renders DB-backed counts       10 unmute restores sound
  3  seeded (old) alerts do not play sound     11 playback failure -> visual alert + message
  4  both WAV files decode in the browser      12 acknowledge via UI persists after reload
  5  enable sound (user click) plays a tone    13 observation persisted (history row after reload)
  6  new WARNING alert -> warning sound        14 stable / trend / stale scenario pages render
  7  escalation -> HIGH-PRIORITY sound
  8  polling + reload do not replay sound
Physical speaker output cannot be verified automatically: "played" means the browser's
HTMLMediaElement.play() promise resolved for the decoded file.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get('CAREPULSE_BASE', 'http://127.0.0.1:8000')
ROOT = Path(__file__).resolve().parents[1]
results = []


def check(name, ok, detail=''):
    results.append({'step': name, 'result': 'PASS' if ok else 'FAIL', 'detail': detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ''))
    return ok


def creds(username):
    for line in (ROOT / 'demo_credentials.local.txt').read_text(encoding='utf-8').splitlines():
        if line.startswith(username + ' :'):
            return line.split(':', 1)[1].strip()
    raise SystemExit('demo credentials not found - run: python manage.py seed_icu_demo --with-demo-users')


def notify_log(page):
    return page.evaluate("() => (window.ICUAlerts ? window.ICUAlerts.state.log : []).filter(e => e.type === 'notify')")


def wait_notify(page, count, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        log = notify_log(page)
        if len(log) >= count and all('played' in e for e in log):
            time.sleep(0.6)  # allow the play() promise to settle
            return notify_log(page)
        time.sleep(0.25)
    return notify_log(page)


def submit_obs(page, **vals):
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
    out.mkdir(parents=True, exist_ok=True)
    shots = out / 'screenshots'
    shots.mkdir(exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('CAREPULSE_BROWSER', 'msedge'), headless=not args.headed)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1.5)
        page = ctx.new_page()
        console_errors = []
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: console_errors.append(str(e)))

        # 1 login
        page.goto(BASE + '/login/')
        page.fill('input[name="username"]', 'demo_nurse')
        page.fill('input[name="password"]', creds('demo_nurse'))
        page.select_option('select[name="role"]', 'nurse')
        page.click('button[type="submit"]')
        page.wait_for_load_state('networkidle')
        check('1 login as demo_nurse', page.url.rstrip('/') == BASE, page.url)

        # 2 dashboard
        page.wait_for_selector('#patient-grid .pt-tile', timeout=10000)
        tiles = page.locator('#patient-grid .pt-tile').count()
        api = page.evaluate("() => fetch('/monitoring/api/dashboard/').then(r => r.json())")
        shown = page.inner_text('[data-kpi="admitted"]')
        check('2 dashboard shows database-backed counts', tiles == api['counts']['admitted'] and shown == str(api['counts']['admitted']),
              f"tiles={tiles} admitted={api['counts']['admitted']} status={api['counts']['status']} active_alerts={api['counts']['active_alerts']}")
        time.sleep(1.5)
        page.screenshot(path=str(shots / '01_dashboard.png'), full_page=True)

        # 3 no replay for old alerts
        time.sleep(6)
        check('3 existing (seeded) alerts do not trigger sound on page load', len(notify_log(page)) == 0,
              f"notify events={len(notify_log(page))}, seen tokens={len(page.evaluate('() => ICUAlerts.seenTokens()'))}")

        # 4 decode
        decoded = page.evaluate("""async () => {
            const ctx = new (window.AudioContext || window.webkitAudioContext)();
            const out = {};
            for (const [k, a] of Object.entries(ICUAlerts.sounds)) {
                const buf = await fetch(a.src).then(r => r.arrayBuffer());
                const audio = await ctx.decodeAudioData(buf);
                out[k] = {duration: +audio.duration.toFixed(2), rate: audio.sampleRate, channels: audio.numberOfChannels};
            }
            return out;
        }""")
        check('4 both alert sounds are served and decodable by the browser',
              decoded['warning']['duration'] > 0.5 and decoded['critical']['duration'] > 0.9, json.dumps(decoded))

        # 5 enable sound (trusted user click)
        page.click('#sound-enable')
        time.sleep(1.2)
        unlock = page.evaluate("() => ICUAlerts.state.log.filter(e => e.type === 'unlock')")
        status = page.inner_text('#sound-status')
        check('5 "Enable sound" click unlocks audio and plays a test tone', bool(unlock) and unlock[-1]['played'] and status == 'Sound on',
              f'status="{status}" log={unlock}')

        # 6 new warning alert on the stable demo patient
        meera = page.evaluate("() => fetch('/monitoring/api/dashboard/').then(r => r.json())")
        meera_id = next(x['id'] for x in meera['patients'] if x['code'] == 'DEMO-ICU-001')
        page.goto(f'{BASE}/monitoring/patients/{meera_id}/')
        page.wait_for_selector('#vital-cards .vital-card')
        status_before = page.inner_text('#mon-banner')
        page.screenshot(path=str(shots / '02_patient_stable_before.png'), full_page=False)
        res = submit_obs(page, heart_rate=104, oxygen_saturation=92, blood_pressure_systolic=118,
                         blood_pressure_diastolic=76, temperature=37.4)
        log = wait_notify(page, 1)
        ok6 = 'Saved observation' in res and len(log) == 1 and log[0]['severity'] == 'warning' and log[0]['played']
        check('6 new WARNING alert plays the warning sound once', ok6, f'result="{res.splitlines()[0]}" log={log}')
        page.wait_for_selector('.icu-toast.sv-warning', timeout=5000)
        check('6b visual toast shown with reason', 'SpO2 92 %' in page.inner_text('#icu-toasts'))
        page.screenshot(path=str(shots / '03_patient_warning_alert.png'), full_page=False)

        # 7 escalation -> critical
        res = submit_obs(page, heart_rate=118, oxygen_saturation=87, blood_pressure_systolic=112,
                         blood_pressure_diastolic=72, temperature=37.6)
        log = wait_notify(page, 2)
        ok7 = len(log) == 2 and log[1]['severity'] == 'critical' and log[1]['played'] and log[1].get('sound') == 'critical'
        check('7 escalation to HIGH PRIORITY plays the high-priority sound', ok7, f'log[1]={log[-1] if log else None}')
        banner = page.inner_text('#mon-banner')
        check('7b monitoring status + explanation updated', 'Critical' in banner and 'SpO2 87 %' in banner, banner.splitlines()[0])
        time.sleep(1.5)
        page.screenshot(path=str(shots / '04_patient_critical_alert.png'), full_page=False)
        page.screenshot(path=str(shots / '05_patient_full.png'), full_page=True)

        # 8 polling + reload do not replay
        time.sleep(12)
        n_after_poll = len(notify_log(page))
        page.reload()
        page.wait_for_selector('#vital-cards .vital-card')
        time.sleep(7)
        n_after_reload = len(notify_log(page))
        check('8 repeated polling and page reload do not replay sound', n_after_poll == 2 and n_after_reload == 0,
              f'after 12 s polling: {n_after_poll} (expected 2); after reload: {n_after_reload} (expected 0)')

        # 9 mute
        page.click('body')  # user gesture re-unlocks audio on the new page (preference persisted)
        time.sleep(0.8)
        muted_ok = page.is_visible('#sound-mute')
        page.click('#sound-mute')
        res = submit_obs(page, temperature=39.4)
        log = wait_notify(page, 1)
        ok9 = muted_ok and len(log) == 1 and not log[0]['played'] and log[0].get('reason') == 'muted'
        page.wait_for_selector('.icu-toast.sv-critical', timeout=5000)
        check('9 mute suppresses sound but the visual alert is still shown', ok9, f'log={log}')

        # 10 unmute
        page.click('#sound-mute')
        check('10 unmute restores sound', page.inner_text('#sound-status') == 'Sound on', page.inner_text('#sound-status'))

        # 11 playback failure fallback
        page.evaluate("""() => {
            const c = ICUAlerts.audioContext(); if (c) { c.suspend(); }
            if (window.AudioContext) { AudioContext.prototype.resume = function () { return Promise.reject(new DOMException('blocked for test', 'NotAllowedError')); }; }
            HTMLMediaElement.prototype.play = function () { return Promise.reject(new DOMException('blocked for test', 'NotAllowedError')); };
        }""")
        res = submit_obs(page, heart_rate=136)
        log = wait_notify(page, 2)
        msg_visible = page.is_visible('#sound-msg')
        toast_ok = 'Heart rate 136 bpm' in page.inner_text('#icu-toasts')
        ok11 = len(log) == 2 and not log[1]['played'] and toast_ok and msg_visible
        check('11 audio failure keeps visual alert and shows a message', ok11,
              f"log={log[-1] if log else None} message='{page.inner_text('#sound-msg') if msg_visible else ''}'")

        # 12 acknowledge persists
        page.reload()
        page.wait_for_selector('#pt-alerts .alert-row')
        first = page.locator('#pt-alerts [data-act="acknowledge"]').first
        alert_id = first.get_attribute('data-id')
        first.click()
        page.wait_for_function(f"() => !document.querySelector('#pt-alerts [data-act=\"acknowledge\"][data-id=\"{alert_id}\"]')", timeout=8000)
        page.reload()
        page.wait_for_selector(f'#pt-alerts [data-alert-id="{alert_id}"]')
        row = page.inner_text(f'#pt-alerts [data-alert-id="{alert_id}"]')
        api_state = page.evaluate(f"() => fetch('/monitoring/api/patients/{meera_id}/').then(r => r.json()).then(j => j.alerts.find(a => a.id == {alert_id}).state)")
        check('12 acknowledgment persists after page reload', 'Acknowledged' in row and api_state == 'acknowledged',
              f'alert #{alert_id} state={api_state}')

        # 13 observation persisted
        hist = page.inner_text('#pt-history')
        check('13 submitted observations persist (visible in history after reload)', '87' in hist and '136' in hist)
        page.screenshot(path=str(shots / '06_patient_after_ack.png'), full_page=True)

        # 14 other scenarios + pages
        data = page.evaluate("() => fetch('/monitoring/api/dashboard/').then(r => r.json())")
        by_code = {x['code']: x for x in data['patients']}
        statuses = {c: by_code[c]['evaluation']['status'] for c in by_code if c.startswith('DEMO-ICU-')}
        check('14 scenario statuses (002 critical, 003 warning, 004 stale, 005 no data)',
              statuses.get('DEMO-ICU-002') == 'critical' and statuses.get('DEMO-ICU-003') == 'warning'
              and statuses.get('DEMO-ICU-004') == 'stale' and statuses.get('DEMO-ICU-005') == 'no_data', json.dumps(statuses))
        for code, fname in (('DEMO-ICU-003', '07_patient_trend.png'), ('DEMO-ICU-004', '08_patient_stale.png'),
                            ('DEMO-ICU-002', '09_patient_breach.png')):
            page.goto(f"{BASE}/monitoring/patients/{by_code[code]['id']}/")
            page.wait_for_selector('#vital-cards .vital-card')
            time.sleep(1.2)
            page.screenshot(path=str(shots / fname), full_page=False)
        page.goto(BASE + '/alerts/')
        page.screenshot(path=str(shots / '10_alerts.png'), full_page=False)
        page.goto(BASE + '/')
        page.wait_for_selector('#patient-grid .pt-tile')
        time.sleep(1.5)
        page.screenshot(path=str(shots / '11_dashboard_after_demo.png'), full_page=True)
        page.screenshot(path=str(shots / '12_dashboard_viewport.png'), full_page=False)

        real_errors = [e for e in console_errors if 'blocked for test' not in e]
        check('15 no JavaScript errors in the browser console', not real_errors, '; '.join(real_errors[:3]))
        browser.close()

    (out / 'e2e_results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    failed = [r for r in results if r['result'] == 'FAIL']
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
