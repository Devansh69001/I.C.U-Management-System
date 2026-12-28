/* Patient monitoring page: vitals, explanation, trends, observation entry, alert lifecycle. */
(function () {
    'use strict';
    const {esc, pill, sevPill, time, dateTime, ago, fmt, getJSON, postJSON} = window.ICU;
    const conf = document.getElementById('pm-config').dataset;
    const TH = JSON.parse(document.getElementById('pm-thresholds').textContent);
    const REFRESH_MS = 15000;
    const charts = {};
    let hours = parseInt(document.getElementById('hours').value, 10);
    let current = JSON.parse(document.getElementById('pm-initial').textContent);

    // ------------------------------------------------------------------ banner + cards
    function renderBanner(p) {
        const ev = p.evaluation;
        const el = document.getElementById('mon-banner');
        el.className = 'mon-banner mb-3 st-' + ev.status;
        const when = ev.latest_at ? 'Last observation ' + dateTime(ev.latest_at) + ' (' + ago(ev.age_minutes) + ')' : 'No observations recorded';
        el.innerHTML = '<div class="d-flex flex-wrap justify-content-between gap-2 align-items-center">' +
            '<div class="fs-5 fw-semibold">Monitoring status: ' + pill(ev.status) + '</div>' +
            '<div class="small text-muted">' + esc(when) + ' · evaluated ' + esc(time(ev.evaluated_at)) +
            (p.latest_source ? ' · source: ' + esc(p.latest_source) : '') + '</div></div>' +
            '<ul>' + ev.explanation.map(x => '<li>' + esc(x) + '</li>').join('') + '</ul>' +
            '<div class="small text-muted mt-1">Rule-based decision support: it explains which configured limit or trend fired. It does not diagnose or recommend treatment.</div>';
    }

    function limitsText(key) {
        const t = TH[key]; if (!t) return '';
        const part = (lo, hi) => [lo != null ? '<' + lo : null, hi != null ? '>' + hi : null].filter(Boolean).join(' / ');
        return 'Warn ' + part(t.warning_low, t.warning_high) + ' · High ' + part(t.critical_low, t.critical_high);
    }

    function card(label, valueHtml, unit, status, key, stale) {
        return '<div class="col-6 col-lg-3"><div class="vital-card vs-' + esc(status) + (stale ? ' is-stale' : '') + '">' +
            '<div class="d-flex justify-content-between align-items-center"><span class="vc-label">' + esc(label) + '</span>' + pill(status) + '</div>' +
            '<div class="vc-value">' + valueHtml + '<span class="vc-unit">' + esc(unit) + '</span></div>' +
            '<div class="small text-muted">' + limitsText(key) + (stale ? ' · <b>last known, not current</b>' : '') + '</div></div></div>';
    }

    function worst(a, b) {
        const r = {critical: 4, warning: 3, trend: 2, normal: 1, unknown: 0};
        return (r[a] || 0) >= (r[b] || 0) ? a : b;
    }

    function renderCards(p) {
        const v = p.evaluation.vitals, stale = p.evaluation.is_stale;
        const s = v.blood_pressure_systolic, d = v.blood_pressure_diastolic;
        document.getElementById('vital-cards').innerHTML =
            card('Heart rate', fmt(v.heart_rate.value), 'bpm', v.heart_rate.status, 'heart_rate', stale) +
            card('SpO₂', fmt(v.oxygen_saturation.value), '%', v.oxygen_saturation.status, 'oxygen_saturation', stale) +
            card('Blood pressure', (s.value != null ? s.value + '/' + fmt(d.value) : '—'), 'mmHg', worst(s.status, d.status), 'blood_pressure_systolic', stale) +
            card('Temperature', fmt(v.temperature.value, 1), '°C', v.temperature.status, 'temperature', stale);
    }

    // ------------------------------------------------------------------ charts
    function limitLine(n, value, color) {
        return {label: 'limit', data: Array(n).fill(value), borderColor: color, borderDash: [5, 4], borderWidth: 1,
                pointRadius: 0, fill: false, yAxisID: undefined};
    }

    function renderCharts(hist) {
        const empty = hist.length === 0;
        document.getElementById('chart-empty').hidden = !empty;
        const labels = hist.map(h => time(h.t));
        const n = labels.length;
        const common = {
            animation: false, responsive: true, maintainAspectRatio: false,
            interaction: {mode: 'index', intersect: false},
            plugins: {legend: {labels: {filter: item => item.text !== 'limit', boxWidth: 12}},
                      tooltip: {filter: item => item.dataset.label !== 'limit'}},
        };
        const hrSets = [
            {label: 'Heart rate (bpm)', data: hist.map(h => h.hr), borderColor: '#b3261e', backgroundColor: '#b3261e', tension: .25, pointRadius: 2, yAxisID: 'y', spanGaps: true},
            {label: 'SpO₂ (%)', data: hist.map(h => h.spo2), borderColor: '#0b5cad', backgroundColor: '#0b5cad', tension: .25, pointRadius: 2, yAxisID: 'y2', spanGaps: true},
            Object.assign(limitLine(n, TH.heart_rate.warning_high, '#e7a7a2'), {yAxisID: 'y'}),
            Object.assign(limitLine(n, TH.oxygen_saturation.warning_low, '#9dbce3'), {yAxisID: 'y2'}),
        ];
        const bpSets = [
            {label: 'Systolic (mmHg)', data: hist.map(h => h.sbp), borderColor: '#5b2a86', backgroundColor: '#5b2a86', tension: .25, pointRadius: 2, yAxisID: 'y', spanGaps: true},
            {label: 'Diastolic (mmHg)', data: hist.map(h => h.dbp), borderColor: '#a07cc5', backgroundColor: '#a07cc5', tension: .25, pointRadius: 2, yAxisID: 'y', spanGaps: true},
            {label: 'Temperature (°C)', data: hist.map(h => h.temp), borderColor: '#c26a00', backgroundColor: '#c26a00', tension: .25, pointRadius: 2, yAxisID: 'y2', spanGaps: true},
            Object.assign(limitLine(n, TH.blood_pressure_systolic.warning_low, '#cdb6e6'), {yAxisID: 'y'}),
        ];
        const specs = {
            'chart-hr': {sets: hrSets, scales: {
                y: {title: {display: true, text: 'bpm'}, suggestedMin: 40, suggestedMax: 140},
                y2: {position: 'right', title: {display: true, text: 'SpO₂ %'}, suggestedMin: 80, max: 100, grid: {drawOnChartArea: false}}}},
            'chart-bp': {sets: bpSets, scales: {
                y: {title: {display: true, text: 'mmHg'}, suggestedMin: 40, suggestedMax: 180},
                y2: {position: 'right', title: {display: true, text: '°C'}, suggestedMin: 35, suggestedMax: 40, grid: {drawOnChartArea: false}}}},
        };
        for (const [id, spec] of Object.entries(specs)) {
            if (!window.Chart) return;
            if (charts[id]) {
                charts[id].data.labels = labels;
                charts[id].data.datasets.forEach((ds, i) => { ds.data = spec.sets[i].data; });
                charts[id].update();
            } else {
                charts[id] = new Chart(document.getElementById(id), {
                    type: 'line', data: {labels, datasets: spec.sets},
                    options: Object.assign({}, common, {scales: Object.assign({x: {ticks: {maxTicksLimit: 10}}}, spec.scales)}),
                });
            }
        }
    }

    // ------------------------------------------------------------------ alerts + history
    function alertCard(a) {
        const canManage = conf.canManage === '1';
        const events = (a.events || []).map(e =>
            '<div><span class="text-muted">' + esc(dateTime(e.at)) + '</span> · <b>' + esc(e.label) + '</b> · ' + esc(e.actor) +
            (e.message ? '<br><span class="text-muted">' + esc(e.message) + '</span>' : '') + '</div>').join('');
        const actions = canManage && a.state !== 'resolved' ?
            '<div class="d-flex flex-wrap gap-2 mt-2">' +
              (a.state === 'open' ? '<button class="btn btn-sm btn-primary" data-act="acknowledge" data-id="' + a.id + '"><i class="bi bi-person-check"></i> Acknowledge</button>' : '') +
              '<input class="form-control form-control-sm" style="max-width:220px" placeholder="Resolution note (optional)" data-note="' + a.id + '" maxlength="255">' +
              '<button class="btn btn-sm btn-outline-success" data-act="resolve" data-id="' + a.id + '"><i class="bi bi-check2-all"></i> Resolve</button>' +
            '</div>' : '';
        return '<div class="alert-row sv-' + esc(a.severity) + (a.state === 'resolved' ? ' is-resolved' : '') + '" data-alert-id="' + a.id + '">' +
            '<div class="d-flex flex-wrap justify-content-between gap-2">' +
              '<div>' + sevPill(a.severity) + ' ' + pill(a.state, a.state_label) +
                (a.kind === 'trend' ? ' ' + pill('trend', 'Worsening trend') : '') +
                (!a.condition_active && a.state !== 'resolved' ? ' <span class="sev sev-stable"><i class="bi bi-arrow-down-circle"></i>Latest reading back in range</span>' : '') + '</div>' +
              '<div class="small text-muted">#' + a.id + ' · raised ' + esc(dateTime(a.triggered_at)) + '</div>' +
            '</div>' +
            '<div class="mt-1">' + esc(a.reason) + '</div>' +
            '<div class="small text-muted">Measured ' + esc(a.measured_value) + ' · limit ' + esc(a.threshold) +
              ' · observation ' + esc(dateTime(a.observed_at)) + (a.occurrence_count > 1 ? ' · seen in ' + a.occurrence_count + ' observations' : '') +
              (a.acknowledged_by ? ' · acknowledged by ' + esc(a.acknowledged_by) + ' at ' + esc(time(a.acknowledged_at)) : '') + '</div>' +
            actions +
            '<details class="mt-1"><summary class="small">Event history (' + (a.events || []).length + ')</summary><div class="alert-events">' + events + '</div></details>' +
            '</div>';
    }

    function renderAlerts(alerts) {
        const box = document.getElementById('pt-alerts');
        box.innerHTML = alerts.length ? alerts.map(alertCard).join('')
            : '<div class="empty-state"><i class="bi bi-bell-slash"></i>No alerts have been raised for this patient.</div>';
    }

    function renderHistory(hist) {
        document.getElementById('hist-count').textContent = hist.length + ' readings in ' + hours + ' h';
        const rows = hist.slice().reverse().map(h =>
            '<tr><td class="text-nowrap">' + esc(dateTime(h.t)) + '</td><td>' + fmt(h.hr) + '</td><td>' + fmt(h.spo2) + '</td>' +
            '<td>' + (h.sbp != null ? h.sbp + '/' + fmt(h.dbp) : '—') + '</td><td>' + fmt(h.temp, 1) + '</td>' +
            '<td class="small text-muted">' + esc(h.source) + (h.by ? ' · ' + esc(h.by) : '') + '</td></tr>').join('');
        document.getElementById('pt-history').innerHTML = rows || '<tr><td colspan="6" class="empty-state">No observations in this window.</td></tr>';
    }

    function render(p) {
        current = p;
        renderBanner(p.patient);
        renderCards(p.patient);
        renderCharts(p.history);
        renderAlerts(p.alerts);
        renderHistory(p.history);
    }

    async function refresh() {
        const err = document.getElementById('pm-error');
        try {
            render(await getJSON(conf.api + '?hours=' + hours));
            err.hidden = true;
        } catch (e) {
            err.textContent = 'Could not refresh monitoring data: ' + e.message + ' Showing the last successful data.';
            err.hidden = false;
        }
    }

    // ------------------------------------------------------------------ actions
    document.getElementById('pt-alerts').addEventListener('click', async ev => {
        const btn = ev.target.closest('[data-act]');
        if (!btn) return;
        btn.disabled = true;
        const id = btn.dataset.id;
        const url = (btn.dataset.act === 'acknowledge' ? conf.ackUrl : conf.resolveUrl).replace('/0/', '/' + id + '/');
        const noteEl = document.querySelector('[data-note="' + id + '"]');
        const body = new URLSearchParams({note: noteEl ? noteEl.value : ''});
        try {
            const r = await fetch(url, {method: 'POST', credentials: 'same-origin', body,
                headers: {'X-CSRFToken': window.ICU.csrfToken(), 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}});
            const j = await r.json();
            if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status);
            await refresh();
            if (window.ICUAlerts) window.ICUAlerts.pollNow();
        } catch (e) {
            btn.disabled = false;
            const err = document.getElementById('pm-error');
            err.textContent = 'Alert update failed: ' + e.message;
            err.hidden = false;
        }
    });

    const form = document.getElementById('obs-form');
    if (form) {
        form.addEventListener('submit', async ev => {
            ev.preventDefault();
            const out = document.getElementById('obs-result');
            const btn = document.getElementById('obs-submit');
            form.querySelectorAll('[data-err]').forEach(e => { e.textContent = ''; });
            form.querySelectorAll('.is-invalid').forEach(e => e.classList.remove('is-invalid'));
            const body = {};
            new FormData(form).forEach((v, k) => { body[k] = v; });
            btn.disabled = true;
            btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Saving…';
            out.innerHTML = '';
            try {
                const r = await postJSON(form.dataset.url, body);
                if (!r.ok) {
                    const errs = r.data.errors || {};
                    Object.entries(errs).forEach(([k, msg]) => {
                        const slot = form.querySelector('[data-err="' + k + '"]');
                        if (slot) slot.textContent = msg;
                        const input = form.querySelector('[name="' + k + '"]');
                        if (input) input.classList.add('is-invalid');
                    });
                    out.innerHTML = '<div class="alert alert-danger py-2 small mb-0">' + esc(r.data.error || 'Could not save the observation.') + ' Nothing was saved.</div>';
                    return;
                }
                const acts = r.data.alert_actions;
                const actTxt = acts.length ? acts.map(a => '<li>' + esc(a.action) + ': ' + esc(a.reason) + '</li>').join('') : '<li>No alert changes.</li>';
                const quiet = acts.some(a => a.action === 'updated') && !acts.some(a => ['created', 'escalated', 'reopened'].includes(a.action))
                    ? '<li>This alert was already active, so no new sound is played.</li>' : '';
                out.innerHTML = '<div class="alert alert-success py-2 small mb-0"><b>Saved observation #' + r.data.observation.id + '</b> at ' +
                    esc(time(r.data.observation.t)) + '. Status: ' + pill(r.data.evaluation.status) + '<ul class="mb-0 mt-1">' + actTxt + quiet + '</ul></div>';
                form.reset();
                await refresh();
                if (window.ICUAlerts) window.ICUAlerts.pollNow();
            } catch (e) {
                out.innerHTML = '<div class="alert alert-danger py-2 small mb-0">Network error - the observation may not have been saved. Check the history table before retrying.</div>';
            } finally {
                btn.disabled = false;
                btn.innerHTML = '<i class="bi bi-save"></i> Save &amp; evaluate';
            }
        });
    }

    document.getElementById('hours').addEventListener('change', e => {
        hours = parseInt(e.target.value, 10);
        const u = new URL(window.location.href); u.searchParams.set('hours', hours);
        window.history.replaceState(null, '', u);
        refresh();
    });

    render(current);
    setInterval(refresh, REFRESH_MS);
    document.addEventListener('icu:feed', e => { if (e.detail.fresh.length) refresh(); });
    document.addEventListener('icu:alert-changed', refresh);
})();
