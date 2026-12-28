/* ICU dashboard: renders /monitoring/api/dashboard/ data and refreshes it. */
(function () {
    'use strict';
    const {esc, pill, sevPill, time, dateTime, ago, fmt, getJSON} = window.ICU;
    const conf = document.getElementById('dash-config').dataset;
    const sparks = {};
    const REFRESH_MS = 10000;

    function vitalCell(label, vitals, key, display) {
        const v = vitals[key] || {};
        return '<div class="pt-v v-' + esc(v.status) + '">' + esc(label) + '<b>' + display + '</b></div>';
    }

    function tile(p) {
        const ev = p.evaluation;
        const vt = ev.vitals || {};
        const sbp = vt.blood_pressure_systolic || {}, dbp = vt.blood_pressure_diastolic || {};
        const bpStatus = [sbp.status, dbp.status].includes('critical') ? 'critical'
            : [sbp.status, dbp.status].includes('warning') ? 'warning' : (sbp.status || 'unknown');
        const bp = (sbp.value != null && dbp.value != null) ? sbp.value + '/' + dbp.value : '—';
        const top = (ev.findings && ev.findings[0]) ? ev.findings[0].reason
            : (ev.explanation && ev.explanation[0]) || '';
        const fresh = ev.status === 'no_data' ? 'No observations yet'
            : (ev.is_stale ? '<b class="text-danger">STALE</b> · last ' : 'Last obs ') + ago(ev.age_minutes);
        const alertsTxt = (p.open_alerts ? '<span class="sev sev-open"><i class="bi bi-bell-fill"></i>' + p.open_alerts + ' unacknowledged</span> ' : '') +
            (p.acknowledged_alerts ? '<span class="sev sev-acknowledged"><i class="bi bi-person-check"></i>' + p.acknowledged_alerts + ' acknowledged</span>' : '');
        return '<div class="col-md-6 col-xxl-4">' +
            '<a class="pt-tile st-' + esc(ev.status) + '" href="' + esc(conf.patientUrl.replace('/0/', '/' + p.id + '/')) + '" data-patient="' + p.id + '">' +
            '<div class="d-flex justify-content-between align-items-start gap-2">' +
              '<div><div class="pt-name">' + esc(p.name) + (p.is_demo ? ' <span class="badge text-bg-light border fw-normal">Synthetic demo</span>' : '') + '</div>' +
              '<div class="small text-muted">' + esc(p.room || 'No room') + ' · ' + esc(p.code) + '</div></div>' +
              pill(ev.status) +
            '</div>' +
            '<div class="pt-vitals">' +
              vitalCell('HR bpm', vt, 'heart_rate', fmt((vt.heart_rate || {}).value)) +
              vitalCell('SpO₂ %', vt, 'oxygen_saturation', fmt((vt.oxygen_saturation || {}).value)) +
              '<div class="pt-v v-' + bpStatus + '">BP mmHg<b>' + bp + '</b></div>' +
              vitalCell('Temp °C', vt, 'temperature', fmt((vt.temperature || {}).value, 1)) +
            '</div>' +
            '<div class="pt-spark"><canvas id="spark-' + p.id + '" aria-label="Heart rate and SpO2 trend, last 6 hours" role="img"></canvas></div>' +
            '<div class="pt-reason">' + esc(top) + '</div>' +
            '<div class="d-flex justify-content-between align-items-center small text-muted mt-auto"><span>' + fresh + '</span><span>' + alertsTxt + '</span></div>' +
            '</a></div>';
    }

    function drawSpark(p) {
        const el = document.getElementById('spark-' + p.id);
        if (!el || !window.Chart) return;
        if (sparks[p.id]) { sparks[p.id].destroy(); }
        const labels = p.spark.t.map(t => time(t));
        sparks[p.id] = new Chart(el, {
            type: 'line',
            data: {labels, datasets: [
                {data: p.spark.hr, borderColor: '#b3261e', borderWidth: 1.6, pointRadius: 0, tension: .3, yAxisID: 'y', spanGaps: true},
                {data: p.spark.spo2, borderColor: '#0b5cad', borderWidth: 1.6, pointRadius: 0, tension: .3, yAxisID: 'y2', spanGaps: true},
            ]},
            options: {animation: false, responsive: true, maintainAspectRatio: false, events: [],
                plugins: {legend: {display: false}, tooltip: {enabled: false}},
                // Fixed physiological ranges so small normal variation is not exaggerated.
                scales: {x: {display: false}, y: {display: false, min: 40, max: 150},
                         y2: {display: false, min: 80, max: 100}}},
        });
    }

    // ---- command-centre filter / search / sort (only on pages that have the controls)
    const ctl = {filter: 'all', q: '', sort: 'urgency'};
    let lastData = null;
    const RANK = {critical: 0, warning: 1, stale: 2, no_data: 3, stable: 4};
    function applyControls(patients) {
        if (!document.getElementById('grid-controls')) return patients;
        let rows = patients.filter(p => {
            const st = p.evaluation.status;
            if (ctl.filter === 'stale' && !(st === 'stale' || st === 'no_data')) return false;
            if (ctl.filter !== 'all' && ctl.filter !== 'stale' && st !== ctl.filter) return false;
            if (ctl.q) {
                const hay = (p.name + ' ' + p.room + ' ' + p.code).toLowerCase();
                if (!hay.includes(ctl.q)) return false;
            }
            return true;
        });
        const by = {
            urgency: (a, b) => (RANK[a.evaluation.status] - RANK[b.evaluation.status]) || a.room.localeCompare(b.room),
            room: (a, b) => a.room.localeCompare(b.room, undefined, {numeric: true}),
            name: (a, b) => a.name.localeCompare(b.name),
            age: (a, b) => (b.evaluation.age_minutes ?? Infinity) - (a.evaluation.age_minutes ?? Infinity),
        }[ctl.sort];
        return rows.slice().sort(by);
    }
    (function wireControls() {
        const box = document.getElementById('grid-controls');
        if (!box) return;
        box.querySelectorAll('[data-filter]').forEach(btn => btn.addEventListener('click', () => {
            box.querySelectorAll('[data-filter]').forEach(b => b.classList.toggle('active', b === btn));
            ctl.filter = btn.dataset.filter;
            if (lastData) render(lastData);
        }));
        document.getElementById('grid-search').addEventListener('input', e => { ctl.q = e.target.value.trim().toLowerCase(); if (lastData) render(lastData); });
        document.getElementById('grid-sort').addEventListener('change', e => { ctl.sort = e.target.value; if (lastData) render(lastData); });
    })();

    function render(data) {
        lastData = data;
        const c = data.counts;
        const set = (k, v) => document.querySelectorAll('[data-kpi="' + k + '"]').forEach(e => { e.textContent = v; });
        set('admitted', c.admitted); set('st_critical', c.status.critical); set('st_warning', c.status.warning);
        set('stale', c.stale_or_missing); set('active', c.active_alerts); set('active_critical', c.active_critical);
        set('active_warning', c.active_warning); set('unack', c.unacknowledged);

        const grid = document.getElementById('patient-grid');
        if (grid) {
            const shown = applyControls(data.patients);
            grid.innerHTML = shown.map(tile).join('');
            const empty = document.getElementById('patient-empty');
            if (empty) empty.hidden = data.patients.length > 0;
            shown.forEach(drawSpark);
            const cnt = document.getElementById('grid-count');
            if (cnt) cnt.textContent = shown.length + ' of ' + data.patients.length + ' shown';
        }

        const ra = document.getElementById('recent-alerts');
        if (ra) ra.innerHTML = data.recent_alerts.length ? data.recent_alerts.map(a =>
            '<tr><td class="text-nowrap">' + esc(dateTime(a.triggered_at)) + '</td>' +
            '<td><a href="' + esc(conf.patientUrl.replace('/0/', '/' + a.patient_id + '/')) + '">' + esc(a.patient_name) + '</a></td>' +
            '<td>' + sevPill(a.severity) + '</td><td class="small">' + esc(a.reason) + '</td><td>' + pill(a.state, a.state_label) + '</td></tr>'
        ).join('') : '<tr><td colspan="5" class="empty-state">No alerts have been raised yet.</td></tr>';

        const rr = document.getElementById('recent-readings');
        if (rr) rr.innerHTML = data.recent_readings.length ? data.recent_readings.map(r =>
            '<tr><td class="text-nowrap">' + esc(dateTime(r.timestamp)) + '</td>' +
            '<td><a href="' + esc(conf.patientUrl.replace('/0/', '/' + r.patient_id + '/')) + '">' + esc(r.patient_name) + '</a></td>' +
            '<td>' + fmt(r.hr) + '</td><td>' + fmt(r.spo2) + '</td><td>' + (r.sbp != null ? r.sbp + '/' + fmt(r.dbp) : '—') + '</td>' +
            '<td>' + fmt(r.temp, 1) + '</td><td class="small text-muted">' + esc(r.source) + '</td></tr>'
        ).join('') : '<tr><td colspan="7" class="empty-state">No readings for admitted patients.</td></tr>';

        const upd = document.getElementById('dash-updated');
        if (upd) upd.textContent = new Date(data.server_time).toLocaleTimeString();
    }

    async function refresh() {
        const errBox = document.getElementById('dash-error') || document.createElement('div');
        try {
            render(await getJSON(conf.api));
            errBox.hidden = true;
        } catch (e) {
            errBox.textContent = 'Could not refresh the dashboard: ' + e.message + ' Showing the last successful data.';
            errBox.hidden = false;
        }
    }

    render(JSON.parse(document.getElementById('dash-initial').textContent));
    setInterval(refresh, REFRESH_MS);
    // Refresh immediately when the notifier sees a new alert or an alert is acknowledged.
    document.addEventListener('icu:feed', e => { if (e.detail.fresh.length) refresh(); });
    document.addEventListener('icu:alert-changed', refresh);
})();
