/* Live "active alerts" panel for role dashboards.
 * Renders the unresolved alerts delivered by the notifier's feed (icu:feed event, every 5 s), so
 * the list stays current without reloading the page (a reload would also lose the sound unlock).
 * Acknowledge / Resolve are server-side POSTs; the server enforces who may perform them.
 */
(function () {
    'use strict';
    const panel = document.querySelector('[data-alert-panel]');
    if (!panel || !window.ICU) return;
    const {esc, pill, sevPill, dateTime, csrfToken} = window.ICU;
    const conf = panel.dataset;
    const canManage = conf.canManage === '1';
    const list = panel.querySelector('[data-alert-list]');
    const status = panel.querySelector('[data-alert-status]');
    const countEl = document.querySelectorAll('[data-active-count]');
    let busy = false;

    function row(a) {
        const url = conf.patientUrl.replace('/0/', '/' + a.patient_id + '/');
        const actions = canManage ? (
            (a.state === 'open' ? '<button class="btn btn-sm btn-primary" data-act="acknowledge" data-id="' + a.id + '"><i class="bi bi-person-check"></i> Acknowledge</button>' : '') +
            '<button class="btn btn-sm btn-outline-success" data-act="resolve" data-id="' + a.id + '"><i class="bi bi-check2-all"></i> Resolve</button>') : '';
        return '<div class="alert-row sv-' + esc(a.severity) + '" data-alert-id="' + a.id + '">' +
            '<div class="d-flex flex-wrap justify-content-between gap-2 align-items-start">' +
              '<div>' + sevPill(a.severity) + ' ' + pill(a.state, a.state_label) +
                (a.kind === 'trend' ? ' ' + pill('trend', 'Worsening trend') : '') +
                (!a.condition_active ? ' <span class="sev sev-stable"><i class="bi bi-arrow-down-circle"></i>Back in range</span>' : '') +
                ' <a class="fw-semibold ms-1" href="' + esc(url) + '">' + esc(a.patient_name) + '</a>' +
                ' <span class="small text-muted">' + esc(a.room) + '</span></div>' +
              '<div class="d-flex gap-2">' + actions + '</div>' +
            '</div>' +
            '<div class="mt-1 small">' + esc(a.reason) + '</div>' +
            '<div class="small text-muted">Measured ' + esc(a.measured_value) + ' · limit ' + esc(a.threshold) +
              ' · observation ' + esc(dateTime(a.observed_at)) + ' · raised ' + esc(dateTime(a.triggered_at)) +
              (a.acknowledged_by ? ' · acknowledged by ' + esc(a.acknowledged_by) : '') + '</div>' +
            '</div>';
    }

    function render(alerts) {
        let rows = alerts;
        if (conf.filter === 'open') rows = rows.filter(a => a.state === 'open');
        rows = rows.slice().sort((a, b) => (a.severity === b.severity ? 0 : a.severity === 'critical' ? -1 : 1));
        countEl.forEach(e => { e.textContent = rows.length; });
        list.innerHTML = rows.length ? rows.map(row).join('')
            : '<div class="empty-state"><i class="bi bi-check-circle"></i>' + esc(conf.emptyText || 'No active alerts.') + '</div>';
    }

    function flash(text, ok) {
        status.innerHTML = '<div class="alert ' + (ok ? 'alert-success' : 'alert-danger') + ' py-1 px-2 small mb-2">' + esc(text) + '</div>';
        clearTimeout(flash._t);
        flash._t = setTimeout(() => { status.innerHTML = ''; }, 5000);
    }

    document.addEventListener('icu:feed', e => { if (!busy) render(e.detail.data.alerts); });

    list.addEventListener('click', async ev => {
        const btn = ev.target.closest('[data-act]');
        if (!btn) return;
        busy = true;
        btn.disabled = true;
        const id = btn.dataset.id, act = btn.dataset.act;
        const url = (act === 'acknowledge' ? conf.ackUrl : conf.resolveUrl).replace('/0/', '/' + id + '/');
        try {
            const r = await fetch(url, {method: 'POST', credentials: 'same-origin',
                headers: {'X-CSRFToken': csrfToken(), 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
                body: new URLSearchParams({note: act === 'resolve' ? 'Resolved from dashboard' : ''})});
            const j = await r.json();
            if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status);
            flash('Alert #' + id + ' ' + (act === 'acknowledge' ? 'acknowledged' : 'resolved') + ' - recorded in the alert history.', true);
            document.dispatchEvent(new CustomEvent('icu:alert-changed', {detail: j.alert}));
        } catch (e) {
            btn.disabled = false;
            flash('Could not update alert #' + id + ': ' + e.message, false);
        } finally {
            busy = false;
            if (window.ICUAlerts) window.ICUAlerts.pollNow();
        }
    });
})();
