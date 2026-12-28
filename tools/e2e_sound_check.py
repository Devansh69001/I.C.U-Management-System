"""Reliability checks for audible alerts ("sometimes it plays, sometimes it doesn't").

    ..\\tools_venv\\Scripts\\python.exe tools\\e2e_sound_check.py --out deliverables\\verification
Uses Edge (Chromium, same engine as Chrome). Alerts are triggered through the observation API for
fictional DEMO-ICU-* patients; reset afterwards with `python manage.py seed_icu_demo --refresh`.
"Played" means the browser started playback (Web Audio / media element) - not speaker output.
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


def check(name, ok, detail=''):
    results.append({'step': name, 'result': 'PASS' if ok else 'FAIL', 'detail': detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ''))


def creds(u):
    for line in (ROOT / 'demo_credentials.local.txt').read_text(encoding='utf-8').splitlines():
        if line.startswith(u + ' :'):
            return line.split(':', 1)[1].strip()
    raise SystemExit('demo credentials missing')


def notify_log(page):
    return page.evaluate("() => ICUAlerts.state.log.filter(e => e.type === 'notify')")


def wait_for(fn, timeout=14):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.3)
    return fn()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    with sync_playwright() as p:
        b = p.chromium.launch(channel=os.environ.get('CAREPULSE_BROWSER', 'msedge'))
        ctx = b.new_context(viewport={'width': 1280, 'height': 800})
        page = ctx.new_page()
        page.goto(BASE + '/login/')
        page.fill('#id_username', 'demo_nurse')
        page.fill('#id_password', creds('demo_nurse'))
        page.select_option('#id_role', 'nurse')
        page.click('button[type="submit"]')
        page.wait_for_load_state('networkidle')
        csrf = next(c['value'] for c in ctx.cookies() if c['name'] == 'csrftoken')
        dash = ctx.request.get(BASE + '/monitoring/api/dashboard/').json()
        ids = {x['code']: x['id'] for x in dash['patients']}

        def trigger(code, **vals):
            r = ctx.request.post(f"{BASE}/monitoring/api/patients/{ids[code]}/observations/", data=json.dumps(vals),
                                 headers={'Content-Type': 'application/json', 'X-CSRFToken': csrf,
                                          'X-Requested-With': 'XMLHttpRequest', 'Referer': BASE + '/'})
            return r.status

        # --- two tabs: tab A never enables sound; tab B enables sound
        tab_a = page
        tab_a.goto(BASE + '/monitoring/')
        tab_b = ctx.new_page()
        tab_b.goto(BASE + '/monitoring/')
        tab_b.click('#sound-enable')
        wait_for(lambda: tab_b.inner_text('#sound-status') == 'Sound on')
        unlock = tab_b.evaluate("() => ICUAlerts.state.log.filter(e => e.type === 'unlock')")
        check('S1 Enable sound plays the test tone through Web Audio', bool(unlock) and unlock[-1]['played']
              and unlock[-1].get('via') == 'webaudio', json.dumps(unlock))
        tab_a.reload()  # tab A loads with the shared 'on' preference but no click -> cannot play
        time.sleep(1)
        status = trigger('DEMO-ICU-001', oxygen_saturation='87')
        log_b = wait_for(lambda: [e for e in notify_log(tab_b) if e.get('played')])
        log_a = notify_log(tab_a)
        check('S2 alert still plays in the tab with sound enabled when another tab cannot play',
              status == 201 and len(log_b) == 1 and log_b[0]['severity'] == 'critical',
              f'tab B played={len(log_b)}, tab A entries={[e.get("reason") for e in log_a]}')

        # --- five consecutive genuinely new alerts must each play
        played_before = len([e for e in notify_log(tab_b) if e.get('played')])
        for code in ('DEMO-ICU-005', 'DEMO-ICU-006', 'DEMO-ICU-004', 'DEMO-ICU-003', 'DEMO-ICU-001'):
            vals = {'heart_rate': '136'} if code == 'DEMO-ICU-001' else {'oxygen_saturation': '86'}
            trigger(code, **vals)
            n = played_before + 1
            wait_for(lambda: len([e for e in notify_log(tab_b) if e.get('played')]) >= n)
            played_before = len([e for e in notify_log(tab_b) if e.get('played')])
        entries = notify_log(tab_b)
        failed = [e for e in entries if not e.get('played')]
        check('S3 five consecutive new alerts each played (no intermittent silence)',
              len([e for e in entries if e.get('played')]) == 6 and not failed,
              f"played={len([e for e in entries if e.get('played')])}, failed={failed}")

        # --- back-to-back sounds must not cut each other off or break later playback
        res = tab_b.evaluate("""async () => {
            const a = await ICUAlerts.testSound('warning');
            const b = await ICUAlerts.testSound('critical');
            const c = await ICUAlerts.testSound('warning');
            return [a, b, c];
        }""")
        check('S4 back-to-back sounds all play (no AbortError / no broken state)',
              all(r['ok'] and r['via'] == 'webaudio' for r in res), json.dumps(res))

        # --- an alert that arrives before the first click on a freshly loaded page is not lost
        tab_b.close()
        tab_a.reload()
        tab_a.wait_for_load_state('networkidle')
        time.sleep(1)
        trigger('DEMO-ICU-002', temperature='39.6')
        waiting = wait_for(lambda: [e for e in notify_log(tab_a) if 'waiting' in str(e.get('reason', ''))])
        tab_a.mouse.click(5, 300)  # the user's first interaction with the page
        played = wait_for(lambda: [e for e in notify_log(tab_a) if e.get('played')], timeout=6)
        check('S5 alert before the first click is played on the first click (not lost)', bool(waiting) and bool(played),
              json.dumps(notify_log(tab_a)))
        check('S6 status shows "Sound on" after the click', tab_a.inner_text('#sound-status') == 'Sound on',
              tab_a.inner_text('#sound-status'))
        b.close()
    (Path(args.out) / 'e2e_sound_results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    failed = [r for r in results if r['result'] == 'FAIL']
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
