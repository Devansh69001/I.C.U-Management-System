/*
 * ICU alert notifier (loaded on every authenticated page).
 *
 * - Polls /monitoring/api/alerts/feed/ (read-only; polling never creates alerts).
 * - An alert is "genuinely new" for this browser when its notification token
 *   (alert id + severity) has never been seen here AND it was raised/escalated within
 *   the server's notify window (default 120 s). Older unseen alerts are recorded as
 *   seen silently, so refreshing a page or opening a new tab never replays sound.
 * - Seen tokens are stored in localStorage (falls back to memory if unavailable). A tab that
 *   cannot play sound (not unlocked / muted) does NOT mark an alert as notified for other
 *   tabs, so another open tab with sound enabled still plays it; tabs claim a token before
 *   playing so the same alert is not played twice.
 * - Sound plays at most once per poll cycle (highest severity wins), only when the
 *   user has enabled sound (browser autoplay rules require a click) and not muted. If an
 *   alert arrives before the first click on a freshly loaded page, it is played on that
 *   first click (within 30 s) instead of being lost.
 * - The poll timer runs in a Web Worker, because Chrome slows page timers in background tabs
 *   to about one per minute, which made sounds late.
 * - Sound is never the only signal: every new alert also shows a visual toast and the
 *   navbar badge; if playback is blocked the user sees a non-intrusive message.
 */
(function () {
    'use strict';
    const cfgEl = document.getElementById('icu-alert-config');
    if (!cfgEl) return;
    const cfg = cfgEl.dataset;
    const POLL_MS = parseInt(cfg.pollMs || '5000', 10);
    const KEY_SEEN = 'icu.notifiedTokens.v1';
    const KEY_SOUND = 'icu.soundPref.v1'; // 'on' | 'muted' | (absent = off)

    const store = {
        get(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
        set(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* private mode etc. */ } },
    };

    let seenList = [];
    try { seenList = JSON.parse(store.get(KEY_SEEN) || '[]'); } catch (e) { seenList = []; }
    const seen = new Set(Array.isArray(seenList) ? seenList : []);

    // ---------------------------------------------------------------- sound engine
    // Primary path: the WAV files are fetched and decoded ONCE into Web Audio buffers; every
    // notification plays through a brand-new AudioBufferSourceNode. Nothing is ever paused,
    // rewound or shared between plays, so overlapping alerts can't cut each other off (the old
    // pause()+currentTime=0+play() pattern raised AbortError and silently broke later sounds).
    // Fallbacks: a fresh HTMLAudioElement per play, then a synthesized tone with the same pattern.
    const SOUND_URLS = {warning: cfg.soundWarning, critical: cfg.soundCritical};
    const sounds = {warning: new Audio(SOUND_URLS.warning), critical: new Audio(SOUND_URLS.critical)};
    Object.values(sounds).forEach(a => { a.preload = 'auto'; });
    const buffers = {warning: null, critical: null};
    const fileOk = {warning: true, critical: true};
    let actx = null;

    function audioCtx() {
        if (!actx) {
            const C = window.AudioContext || window.webkitAudioContext;
            if (C) { try { actx = new C(); } catch (e) { actx = null; } }
        }
        return actx;
    }

    // Must be called from a user gesture (click / key) the first time on each page.
    function resumeAudio() {
        const ctx = audioCtx();
        if (!ctx) return Promise.resolve(false);
        if (ctx.state === 'running') return Promise.resolve(true);
        // Chrome leaves resume() pending (it neither resolves nor rejects) until a user gesture.
        return Promise.race([
            ctx.resume().then(() => ctx.state === 'running').catch(() => false),
            new Promise(done => setTimeout(() => done(ctx.state === 'running'), 1000)),
        ]);
    }

    function loadSound(key, url) {
        SOUND_URLS[key] = url;
        sounds[key] = new Audio(url);
        sounds[key].preload = 'auto';
        buffers[key] = null;
        const ctx = audioCtx();
        return fetch(url, {credentials: 'same-origin'})
            .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); })
            .then(data => (ctx ? new Promise((ok, fail) => ctx.decodeAudioData(data, ok, fail)) : null))
            .then(buf => { buffers[key] = buf; fileOk[key] = true; return true; })
            .catch(err => {
                fileOk[key] = false;
                state.log.push({at: new Date().toISOString(), type: 'file-error', sound: key, error: String(err && err.message || err)});
                return false;
            });
    }

    // Speakers, Bluetooth and HDMI outputs often sleep when idle and swallow the start of a short
    // sound. A practically inaudible lead-in wakes the output, and the pattern is played twice.
    const LEAD_IN = 0.4, BURSTS = 2, BURST_GAP = 0.5;

    function playBuffer(buf) {
        const ctx = audioCtx();
        const start = ctx.currentTime + 0.01;
        const wake = ctx.createOscillator(), quiet = ctx.createGain();
        wake.frequency.value = 60;
        quiet.gain.value = 0.001;
        wake.connect(quiet).connect(ctx.destination);
        wake.start(start);
        wake.stop(start + LEAD_IN);
        for (let i = 0; i < BURSTS; i++) {
            const src = ctx.createBufferSource();
            src.buffer = buf;
            src.connect(ctx.destination);
            src.start(start + LEAD_IN + i * (buf.duration + BURST_GAP));
        }
    }

    function synth(key) {
        const ctx = audioCtx();
        const pattern = key === 'critical'
            ? {f: 880, d: 0.13, gap: 0.075, groups: [3, 2], groupGap: 0.22, amp: 0.6}
            : {f: 660, d: 0.16, gap: 0.11, groups: [3], groupGap: 0, amp: 0.5};
        let t = ctx.currentTime + 0.02;
        pattern.groups.forEach(n => {
            for (let i = 0; i < n; i++) {
                const o = ctx.createOscillator(), g = ctx.createGain();
                o.frequency.value = pattern.f; o.type = 'sine';
                g.gain.setValueAtTime(0, t);
                g.gain.linearRampToValueAtTime(pattern.amp, t + 0.012);
                g.gain.setValueAtTime(pattern.amp, t + pattern.d - 0.012);
                g.gain.linearRampToValueAtTime(0, t + pattern.d);
                o.connect(g).connect(ctx.destination);
                o.start(t); o.stop(t + pattern.d + 0.01);
                t += pattern.d + pattern.gap;
            }
            t += pattern.groupGap;
        });
    }

    // Resolves with 'webaudio' | 'element' | 'synth'; rejects (NotAllowedError) when the browser blocks audio.
    function playSound(sev) {
        const key = sev === 'critical' ? 'critical' : 'warning';
        return resumeAudio().then(running => {
            if (running && buffers[key]) { playBuffer(buffers[key]); return 'webaudio'; }
            if (running && !fileOk[key]) { synth(key); return 'synth'; }
            // Web Audio unavailable/blocked or buffer not decoded yet: a fresh element per play.
            if (!fileOk[key]) {
                throw Object.assign(new Error('audio blocked and sound file unavailable'), {name: 'NotAllowedError'});
            }
            const el = new Audio(SOUND_URLS[key]);
            return el.play().then(() => 'element');
        });
    }

    const state = {
        soundPref: store.get(KEY_SOUND) || 'off',
        unlocked: false,
        blocked: false,
        feedOnline: true,
        polls: 0,
        log: [], // notification + playback log (inspectable from devtools / tests)
        lastFeed: null,
        timer: null,
        pending: null, // a notification that arrived before the first click on this page
    };
    const tabId = Math.random().toString(36).slice(2);
    loadSound('warning', SOUND_URLS.warning);
    loadSound('critical', SOUND_URLS.critical);

    const tabSeen = new Set();  // tokens shown in THIS tab without sound

    function refreshSeenFromStorage() {
        try { (JSON.parse(store.get(KEY_SEEN) || '[]') || []).forEach(t => seen.add(t)); } catch (e) { /* ignore */ }
    }

    // Best-effort cross-tab lock so two tabs with sound enabled don't both play the same alert.
    function claim(token) {
        const key = 'icu.claim.' + token;
        const now = Date.now();
        try {
            const cur = JSON.parse(window.localStorage.getItem(key) || 'null');
            if (cur && cur.tab !== tabId && now - cur.t < 60000) return false;
            window.localStorage.setItem(key, JSON.stringify({tab: tabId, t: now}));
            return JSON.parse(window.localStorage.getItem(key)).tab === tabId;
        } catch (e) { return true; }
    }

    function persistSeen() {
        const arr = Array.from(seen).slice(-500);
        store.set(KEY_SEEN, JSON.stringify(arr));
    }

    function csrfToken() {
        const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : '';
    }

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    }

    function fmtTime(iso) {
        if (!iso) return '';
        const d = new Date(iso);
        return d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
    }

    // ---------------------------------------------------------------- sound UI
    function renderSoundUi(message) {
        const status = document.getElementById('sound-status');
        const enableBtn = document.getElementById('sound-enable');
        const muteBtn = document.getElementById('sound-mute');
        if (!status) return;
        status.classList.remove('ss-on', 'ss-blocked');
        if (state.blocked) {
            status.textContent = 'Sound blocked by browser';
            status.classList.add('ss-blocked');
        } else if (state.soundPref === 'on' && state.unlocked) {
            status.textContent = 'Sound on';
            status.classList.add('ss-on');
        } else if (state.soundPref === 'on') {
            status.textContent = 'Sound: click Enable';
        } else if (state.soundPref === 'muted') {
            status.textContent = 'Sound muted';
        } else {
            status.textContent = 'Sound off';
        }
        if (enableBtn) enableBtn.hidden = state.unlocked && !state.blocked;
        if (muteBtn) {
            muteBtn.hidden = !(state.unlocked && !state.blocked);
            const muted = state.soundPref === 'muted';
            muteBtn.innerHTML = muted ? '<i class="bi bi-volume-up"></i> Unmute' : '<i class="bi bi-volume-mute"></i> Mute';
            muteBtn.setAttribute('aria-pressed', muted ? 'true' : 'false');
        }
        status.title = message || '';
        if (message) showInfo(message);
    }

    function showInfo(text) {
        const el = document.getElementById('sound-msg');
        if (!el) return;
        el.textContent = text;
        el.hidden = false;
        clearTimeout(showInfo._t);
        showInfo._t = setTimeout(() => { el.hidden = true; }, 6000);
    }

    // Must run inside a user gesture (click) to satisfy autoplay policies.
    function enableSound() {
        state.soundPref = 'on';
        store.set(KEY_SOUND, 'on');
        return playSound('warning').then(via => {
            state.unlocked = true;
            state.blocked = false;
            state.log.push({at: new Date().toISOString(), type: 'unlock', played: true, sound: 'warning', via});
            renderSoundUi('Alert sound enabled (test tone played).');
            return true;
        }).catch(err => {
            state.blocked = true;
            state.log.push({at: new Date().toISOString(), type: 'unlock', played: false, error: String(err && err.name || err)});
            renderSoundUi('The browser blocked audio playback. Visual alerts remain active; click "Enable sound" again or allow sound for this site.');
            return false;
        });
    }

    function toggleMute() {
        state.soundPref = state.soundPref === 'muted' ? 'on' : 'muted';
        store.set(KEY_SOUND, state.soundPref);
        renderSoundUi();
    }

    // Show on each alert toast whether its sound played (and if not, why) - makes audio problems visible.
    function setToastSound(alertIds, text, kind) {
        (alertIds || []).forEach(id => document.querySelectorAll('.icu-toast[data-alert-id="' + id + '"] [data-sound-line]').forEach(el => {
            el.textContent = text;
            el.className = 'small t-sound t-sound-' + kind;
        }));
    }

    function playFor(severity, alertIds) {
        const entry = {at: new Date().toISOString(), type: 'notify', severity, alerts: alertIds, played: false};
        state.log.push(entry);
        const label = severity === 'critical' ? 'high-priority' : 'warning';
        if (state.soundPref !== 'on') {
            entry.reason = state.soundPref === 'muted' ? 'muted' : 'sound not enabled';
            setToastSound(alertIds, state.soundPref === 'muted' ? '🔇 Sound muted - click Unmute to hear alerts'
                : '🔇 No sound: click "Enable sound" (top bar) to hear alerts', 'off');
            return;
        }
        if (!state.unlocked) {
            setToastSound(alertIds, '⏳ Sound waiting - click anywhere on the page (browsers need one click after each page load)', 'wait');
            const ids = alertIds;
            entry.onPlayed = () => setToastSound(ids, '🔊 ' + label + ' sound played after your click', 'ok');
            entry.reason = 'waiting for the first click on this page';
            const prev = state.pending;
            if (!prev || (severity === 'critical' && prev.severity !== 'critical')) {
                state.pending = {severity, alertIds, at: Date.now(), entry};
            }
            renderSoundUi('New alert - click anywhere on the page to hear it (browsers require a click after each page load).');
            return;
        }
        playSound(severity).then(via => {
            entry.played = true;
            entry.via = via;
            entry.sound = severity === 'critical' ? 'critical' : 'warning';
            setToastSound(alertIds, '🔊 ' + label + ' sound played - if you heard nothing, check volume / output device', 'ok');
        }).catch(err => {
            entry.error = String(err && err.name || err);
            setToastSound(alertIds, '⚠ Sound blocked by the browser (' + entry.error + ') - click "Enable sound" or allow sound for this site', 'off');
            state.blocked = true;
            state.unlocked = false;
            renderSoundUi('Audio playback failed (' + entry.error + '). Visual alerts remain active. Click the page or "Enable sound" to retry.');
        });
    }

    // ---------------------------------------------------------------- toasts
    function toast(a) {
        const box = document.getElementById('icu-toasts');
        if (!box) return;
        // An escalation replaces the earlier toast for the same alert (avoid stale information).
        box.querySelectorAll('[data-alert-id="' + a.id + '"]').forEach(old => old.remove());
        while (box.children.length >= 4) box.removeChild(box.firstChild);
        const el = document.createElement('div');
        el.className = 'icu-toast sv-' + a.severity;
        el.setAttribute('role', a.severity === 'critical' ? 'alert' : 'status');
        el.dataset.alertId = a.id;
        const sevLabel = a.severity === 'critical' ? 'HIGH PRIORITY' : 'WARNING';
        el.innerHTML =
            '<div class="d-flex justify-content-between align-items-start gap-2">' +
              '<div class="t-title"><i class="bi ' + (a.severity === 'critical' ? 'bi-exclamation-octagon-fill text-danger' : 'bi-exclamation-triangle-fill text-warning') + '"></i> ' +
                esc(sevLabel) + ' · ' + esc(a.patient_name) + (a.room ? ' · ' + esc(a.room) : '') + '</div>' +
              '<button type="button" class="btn-close btn-sm" aria-label="Dismiss notification"></button>' +
            '</div>' +
            '<div class="t-body">' + esc(a.reason) + '<br><span class="text-muted">Raised ' + esc(fmtTime(a.triggered_at)) +
              ' · observation ' + esc(fmtTime(a.observed_at)) + '</span></div>' +
            '<div class="small t-sound" data-sound-line>🔈 Checking sound…</div>' +
            '<div class="d-flex gap-2">' +
              '<a class="btn btn-sm btn-outline-primary" href="' + esc(cfg.patientUrl.replace('/0/', '/' + a.patient_id + '/')) + '">Open patient</a>' +
              (cfg.canManage === '1' ? '<button type="button" class="btn btn-sm btn-primary" data-ack="' + a.id + '">Acknowledge</button>' : '') +
            '</div>';
        el.querySelector('.btn-close').addEventListener('click', () => el.remove());
        const ackBtn = el.querySelector('[data-ack]');
        if (ackBtn) ackBtn.addEventListener('click', () => {
            ackBtn.disabled = true;
            acknowledge(a.id).then(ok => { if (ok) el.remove(); else ackBtn.disabled = false; });
        });
        box.appendChild(el);
        if (a.severity !== 'critical') setTimeout(() => el.remove(), 30000);
    }

    function acknowledge(id) {
        return fetch(cfg.ackUrl.replace('/0/', '/' + id + '/'), {
            method: 'POST', credentials: 'same-origin',
            headers: {'X-CSRFToken': csrfToken(), 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
        }).then(r => r.json().then(j => ({ok: r.ok, j}))).then(({ok, j}) => {
            if (!ok) { showInfo(j.error || 'Could not acknowledge alert.'); return false; }
            pollNow();
            document.dispatchEvent(new CustomEvent('icu:alert-changed', {detail: j.alert}));
            return true;
        }).catch(() => { showInfo('Network error - alert not acknowledged.'); return false; });
    }

    // ---------------------------------------------------------------- feed
    function setFeedStatus(online, text) {
        state.feedOnline = online;
        const el = document.getElementById('feed-status');
        if (!el) return;
        el.classList.toggle('offline', !online);
        el.innerHTML = online ? '<i class="bi bi-broadcast"></i> Live' : '<i class="bi bi-wifi-off"></i> ' + esc(text || 'Alert feed offline');
    }

    function updateBadge(n) {
        document.querySelectorAll('[data-unack-badge]').forEach(b => {
            b.textContent = n;
            b.hidden = !n;
        });
    }

    function handleFeed(data) {
        state.lastFeed = data;
        const serverNow = Date.parse(data.server_time);
        const windowMs = (data.notify_window_seconds || 120) * 1000;
        const fresh = [], elsewhere = [];
        const canPlay = state.soundPref === 'on' && state.unlocked;
        refreshSeenFromStorage();
        for (const a of data.alerts) {
            if (seen.has(a.token) || tabSeen.has(a.token)) continue;
            const age = serverNow - Date.parse(a.triggered_at);
            const isNew = a.state === 'open' && age <= windowMs;
            if (!isNew) { seen.add(a.token); continue; }  // old alert: remember silently
            if (canPlay) {
                if (!claim(a.token)) { tabSeen.add(a.token); elsewhere.push(a); continue; }  // another tab is playing it
                seen.add(a.token);
            } else {
                tabSeen.add(a.token);  // visual only here; leave it for a tab that can play sound
            }
            fresh.push(a);
        }
        persistSeen();
        if (elsewhere.length) {
            elsewhere.forEach(toast);
            setToastSound(elsewhere.map(a => a.id), '🔊 Sound played in another CarePulse tab', 'ok');
        }
        if (fresh.length) {
            fresh.forEach(toast);
            const sev = fresh.some(a => a.severity === 'critical') ? 'critical' : 'warning';
            playFor(sev, fresh.map(a => a.id));
        }
        updateBadge(data.unacknowledged);
        document.dispatchEvent(new CustomEvent('icu:feed', {detail: {data, fresh}}));
    }

    let ticker = null;
    try {
        const src = 'let t;onmessage=e=>{clearTimeout(t);if(e.data>=0)t=setTimeout(()=>postMessage(0),e.data);}';
        const url = URL.createObjectURL(new Blob([src], {type: 'text/javascript'}));
        ticker = new Worker(url);
        ticker.onmessage = () => poll();
        ticker.onerror = () => { if (ticker) { ticker = null; schedule(POLL_MS); } };
    } catch (e) { ticker = null; }

    function schedule(ms) {  // ms < 0 cancels
        clearTimeout(state.timer);
        if (ticker) ticker.postMessage(ms);
        else if (ms >= 0) state.timer = setTimeout(poll, ms);
    }

    let backoff = POLL_MS;
    function poll() {
        schedule(-1);
        return fetch(cfg.feedUrl, {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
            .then(r => {
                if (r.status === 401) { setFeedStatus(false, 'Session expired - log in again'); throw new Error('auth'); }
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json();
            })
            .then(data => {
                handleFeed(data);
                state.polls += 1;
                setFeedStatus(true);
                backoff = POLL_MS;
                schedule(POLL_MS);
            })
            .catch(err => {
                if (String(err.message) === 'auth') return;
                setFeedStatus(false, 'Alert feed offline - retrying');
                backoff = Math.min(backoff * 2, 60000);
                schedule(backoff);
            });
    }
    function pollNow() { return poll(); }

    document.addEventListener('DOMContentLoaded', () => {
        const enableBtn = document.getElementById('sound-enable');
        const muteBtn = document.getElementById('sound-mute');
        if (enableBtn) enableBtn.addEventListener('click', enableSound);
        if (muteBtn) muteBtn.addEventListener('click', toggleMute);
        // Browsers only allow audio after a user gesture on each page. Any click/key unlocks it
        // (without touching the sound files, so nothing that is playing can be cut off).
        const needsUnlock = () => state.soundPref === 'on' && (!state.unlocked || state.blocked);
        const unlocked = () => {
            if (!needsUnlock()) return;
            state.unlocked = true;
            state.blocked = false;
            renderSoundUi();
            const p = state.pending;
            state.pending = null;
            if (p && Date.now() - p.at < 30000) {
                p.entry.reason = 'played after first click';
                playSound(p.severity).then(via => {
                    p.entry.played = true; p.entry.via = via; p.entry.sound = p.severity;
                    if (p.entry.onPlayed) p.entry.onPlayed();
                })
                    .catch(err => { p.entry.error = String(err && err.name || err); });
            }
        };
        const unlock = () => {
            if (!needsUnlock()) return;
            resumeAudio().then(running => { if (running || !audioCtx()) unlocked(); });
        };
        const ctx = audioCtx();
        if (ctx) ctx.addEventListener('statechange', () => { if (ctx.state === 'running') unlocked(); });
        unlock();  // Chrome may already allow audio here (e.g. after clicking a link within the site)
        document.addEventListener('pointerdown', unlock, true);
        document.addEventListener('keydown', unlock, true);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) pollNow(); });
        renderSoundUi();
        poll();
    });

    function testSound(sev) {
        if (state.soundPref !== 'on') { state.soundPref = 'on'; store.set(KEY_SOUND, 'on'); }
        return playSound(sev).then(via => {
            state.unlocked = true; state.blocked = false; renderSoundUi();
            return {ok: true, via};
        }).catch(err => ({ok: false, error: String(err && err.name || err)}));
    }

    function resetPreferences() {
        try { window.localStorage.removeItem(KEY_SOUND); window.localStorage.removeItem(KEY_SEEN); } catch (e) { /* ignore */ }
        seen.clear();
        state.soundPref = 'off';
        renderSoundUi();
    }

    const VERSION = 'sound-engine-3 (Web Audio)';

    function diagnostics() {
        const ctx = audioCtx();
        return {
            script: VERSION,
            browser: navigator.userAgent.replace(/^.*\) /, ''),
            soundPreference: state.soundPref,
            unlockedOnThisPage: state.unlocked,
            blocked: state.blocked,
            audioContext: ctx ? ctx.state : 'unavailable',
            warningSoundDecoded: !!buffers.warning,
            criticalSoundDecoded: !!buffers.critical,
            backgroundTimer: ticker ? 'worker' : 'page',
            feedOnline: state.feedOnline,
            pollsSinceLoad: state.polls,
            alertsShownInThisTabWithoutSound: tabSeen.size,
            recentEvents: state.log.slice(-8).map(e => ({at: e.at, type: e.type, severity: e.severity, played: e.played,
                                                         via: e.via, reason: e.reason, error: e.error})),
        };
    }

    window.ICUAlerts = {pollNow, enableSound, toggleMute, acknowledge, testSound, resetPreferences, state, sounds,
                        fileOk, buffers, loadSound, audioContext: audioCtx, diagnostics, version: VERSION,
                        seenTokens: () => Array.from(seen)};
})();
