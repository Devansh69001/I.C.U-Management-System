/* Shared helpers for the ICU monitoring pages. */
window.ICU = (function () {
    'use strict';
    const STATUS_LABEL = {
        critical: 'Critical', warning: 'Warning', stable: 'Stable', stale: 'Stale data',
        no_data: 'No data', normal: 'Normal', unknown: 'Not measured', trend: 'Trend',
        open: 'Open', acknowledged: 'Acknowledged', resolved: 'Resolved',
    };
    const STATUS_ICON = {
        critical: 'bi-exclamation-octagon-fill', warning: 'bi-exclamation-triangle-fill', stable: 'bi-check-circle-fill',
        stale: 'bi-hourglass-split', no_data: 'bi-question-circle', normal: 'bi-check-circle', unknown: 'bi-dash-circle',
        trend: 'bi-graph-down-arrow', open: 'bi-bell-fill', acknowledged: 'bi-person-check', resolved: 'bi-check2-all',
    };

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    }
    function pill(status, label) {
        return '<span class="sev sev-' + esc(status) + '"><i class="bi ' + (STATUS_ICON[status] || 'bi-circle') + '"></i>' +
            esc(label || STATUS_LABEL[status] || status) + '</span>';
    }
    function sevPill(sev) { return pill(sev, sev === 'critical' ? 'High priority' : 'Warning'); }
    function time(iso) {
        if (!iso) return '—';
        return new Date(iso).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
    }
    function dateTime(iso) {
        if (!iso) return '—';
        return new Date(iso).toLocaleString([], {day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'});
    }
    function ago(mins) {
        if (mins == null) return 'never';
        if (mins < 1) return 'just now';
        if (mins < 60) return Math.round(mins) + ' min ago';
        if (mins < 48 * 60) return (mins / 60).toFixed(1) + ' h ago';
        return Math.round(mins / 1440) + ' days ago';
    }
    function fmt(v, digits) {
        if (v == null) return '—';
        return digits ? Number(v).toFixed(digits) : String(v);
    }
    function csrfToken() {
        const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : '';
    }
    async function getJSON(url) {
        const r = await fetch(url, {credentials: 'same-origin', headers: {'Accept': 'application/json'}});
        if (r.status === 401) throw new Error('Your session has expired - please log in again.');
        if (!r.ok) throw new Error('Server returned HTTP ' + r.status);
        return r.json();
    }
    async function postJSON(url, body) {
        const r = await fetch(url, {
            method: 'POST', credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'Accept': 'application/json',
                      'X-CSRFToken': csrfToken(), 'X-Requested-With': 'XMLHttpRequest'},
            body: JSON.stringify(body || {}),
        });
        let data = {};
        try { data = await r.json(); } catch (e) { data = {error: 'Unexpected response (HTTP ' + r.status + ')'}; }
        return {ok: r.ok, status: r.status, data};
    }
    return {esc, pill, sevPill, time, dateTime, ago, fmt, csrfToken, getJSON, postJSON, STATUS_LABEL};
})();
