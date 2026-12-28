"""Explainable ICU early-warning engine (rule-based, NOT machine learning).

This module is deliberately free of Django model imports so it can be unit-tested
in isolation. It works on plain dictionaries:

    observation = {'timestamp': aware datetime, 'heart_rate': 88, 'oxygen_saturation': 97,
                   'blood_pressure_systolic': 120, 'blood_pressure_diastolic': 78,
                   'temperature': 37.0}

IMPORTANT: every threshold below is a DEMONSTRATION value chosen to be broadly in line
with commonly published adult early-warning bands. They are NOT clinically validated,
are not a published scoring system, and must be reviewed by clinicians before any
real-world use. The engine supports decision-making; it does not diagnose or treat.

Pipeline: validate_observation() -> evaluate() -> Evaluation(status, findings, explanation)
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

VITALS = (
    'heart_rate',
    'oxygen_saturation',
    'blood_pressure_systolic',
    'blood_pressure_diastolic',
    'temperature',
)

DEFAULT_CONFIG: dict[str, Any] = {
    # A patient whose most recent observation is older than this is "stale":
    # the last values are shown as last-known, never as current/normal.
    'STALE_AFTER_MINUTES': 30,
    # Trend detection looks at readings inside this window ending at the latest reading.
    'TREND_WINDOW_MINUTES': 120,
    'TREND_MIN_READINGS': 4,
    # Share of consecutive steps that must move in the worsening direction (or stay flat).
    'TREND_MIN_CONSISTENCY': 0.6,
    # Reject observations time-stamped further than this in the future.
    'MAX_FUTURE_SKEW_MINUTES': 5,
    # Demonstration alert thresholds. A value strictly below *_low or strictly above
    # *_high triggers the corresponding severity. "critical" = high-priority alert.
    'THRESHOLDS': {
        'heart_rate': {'label': 'Heart rate', 'unit': 'bpm', 'short': 'hr',
                       'warning_low': 50, 'warning_high': 110, 'critical_low': 40, 'critical_high': 130},
        'oxygen_saturation': {'label': 'SpO2', 'unit': '%', 'short': 'spo2',
                              'warning_low': 94, 'critical_low': 90},
        'blood_pressure_systolic': {'label': 'Systolic BP', 'unit': 'mmHg', 'short': 'sbp',
                                    'warning_low': 100, 'warning_high': 160,
                                    'critical_low': 90, 'critical_high': 180},
        'blood_pressure_diastolic': {'label': 'Diastolic BP', 'unit': 'mmHg', 'short': 'dbp',
                                     'warning_low': 50, 'warning_high': 100,
                                     'critical_low': 40, 'critical_high': 110},
        'temperature': {'label': 'Temperature', 'unit': '°C', 'short': 'temp',
                        'warning_low': 36.0, 'warning_high': 38.0,
                        'critical_low': 35.0, 'critical_high': 39.0},
    },
    # Worsening-trend rules (always "warning" severity). min_change is the absolute change
    # between the first and last reading in the window, in the worsening direction.
    'TRENDS': {
        'heart_rate': {'direction': 'up', 'min_change': 15},
        'oxygen_saturation': {'direction': 'down', 'min_change': 4},
        'blood_pressure_systolic': {'direction': 'down', 'min_change': 20},
        'temperature': {'direction': 'up', 'min_change': 1.0},
    },
    # Physiologically plausible input ranges; values outside are rejected as entry errors.
    'VALID_RANGES': {
        'heart_rate': (20, 250),
        'oxygen_saturation': (50, 100),
        'blood_pressure_systolic': (50, 260),
        'blood_pressure_diastolic': (20, 160),
        'temperature': (30.0, 43.0),
    },
}

SEVERITY_RANK = {'stable': 0, 'warning': 1, 'critical': 2}


def build_config(overrides: dict | None = None) -> dict:
    """Merge user overrides (e.g. settings.ICU_MONITORING) onto DEFAULT_CONFIG (one level deep per vital)."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in (overrides or {}).items():
        if key in ('THRESHOLDS', 'TRENDS', 'VALID_RANGES') and isinstance(value, dict):
            for vital, spec in value.items():
                if isinstance(spec, dict) and isinstance(cfg[key].get(vital), dict):
                    cfg[key][vital].update(spec)
                else:
                    cfg[key][vital] = spec
        else:
            cfg[key] = value
    return cfg


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _to_number(raw, integer: bool):
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = raw.strip()
        if raw == '':
            return None
    if isinstance(raw, bool):
        raise ValueError('not a number')
    num = float(raw)
    if num != num or num in (float('inf'), float('-inf')):
        raise ValueError('not a finite number')
    if integer:
        if abs(num - round(num)) > 1e-9:
            raise ValueError('must be a whole number')
        return int(round(num))
    return round(num, 1)


def validate_observation(data: dict, now: datetime, config: dict | None = None):
    """Validate raw observation input.

    Returns (cleaned, errors). `cleaned` contains only the five vitals (None when not
    measured) plus 'timestamp'. `errors` maps field -> message; empty when valid.
    """
    cfg = config or DEFAULT_CONFIG
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for vital in VITALS:
        spec = cfg['THRESHOLDS'][vital]
        try:
            value = _to_number(data.get(vital), integer=(vital != 'temperature'))
        except (TypeError, ValueError) as exc:
            errors[vital] = f"{spec['label']}: {exc}."
            continue
        if value is not None:
            lo, hi = cfg['VALID_RANGES'][vital]
            if not (lo <= value <= hi):
                errors[vital] = (f"{spec['label']} {value} {spec['unit']} is outside the plausible "
                                 f"range {lo}-{hi} {spec['unit']}; please re-check the reading.")
                continue
        cleaned[vital] = value

    sbp, dbp = cleaned.get('blood_pressure_systolic'), cleaned.get('blood_pressure_diastolic')
    if sbp is not None and dbp is not None and dbp >= sbp:
        errors['blood_pressure_diastolic'] = 'Diastolic BP must be lower than systolic BP.'
    if (sbp is None) != (dbp is None) and 'blood_pressure_systolic' not in errors \
            and 'blood_pressure_diastolic' not in errors:
        errors['blood_pressure_systolic'] = 'Enter both systolic and diastolic BP, or neither.'

    if not errors and all(cleaned.get(v) is None for v in VITALS):
        errors['__all__'] = 'Enter at least one vital sign.'

    ts = data.get('timestamp') or now
    if not isinstance(ts, datetime):
        errors['timestamp'] = 'Invalid observation time.'
    elif ts.tzinfo is None:
        errors['timestamp'] = 'Observation time must include a time zone.'
    elif ts > now + timedelta(minutes=cfg['MAX_FUTURE_SKEW_MINUTES']):
        errors['timestamp'] = 'Observation time cannot be in the future.'
    cleaned['timestamp'] = ts
    return cleaned, errors


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    rule_key: str
    kind: str  # 'threshold' | 'trend'
    parameter: str
    label: str
    severity: str  # 'warning' | 'critical'
    value: Any
    value_display: str
    threshold: str
    reason: str

    def as_dict(self):
        return dict(self.__dict__)


@dataclass
class Evaluation:
    status: str  # 'stable' | 'warning' | 'critical' | 'stale' | 'no_data'
    findings: list = field(default_factory=list)
    vitals: dict = field(default_factory=dict)
    latest_at: datetime | None = None
    age_minutes: float | None = None
    is_stale: bool = False
    missing: list = field(default_factory=list)
    explanation: list = field(default_factory=list)
    evaluated_at: datetime | None = None
    trend_readings: int = 0

    @property
    def highest_severity(self):
        best = 'stable'
        for f in self.findings:
            if SEVERITY_RANK[f.severity] > SEVERITY_RANK[best]:
                best = f.severity
        return best

    def as_dict(self):
        return {
            'status': self.status,
            'findings': [f.as_dict() for f in self.findings],
            'vitals': self.vitals,
            'latest_at': self.latest_at.isoformat() if self.latest_at else None,
            'age_minutes': None if self.age_minutes is None else round(self.age_minutes, 1),
            'is_stale': self.is_stale,
            'missing': self.missing,
            'explanation': self.explanation,
            'evaluated_at': self.evaluated_at.isoformat() if self.evaluated_at else None,
            'trend_readings': self.trend_readings,
        }


def _fmt(value, unit):
    if value is None:
        return '—'
    v = float(value)
    if unit == '°C':
        return f"{v:.1f} {unit}"
    return f"{int(v) if v.is_integer() else round(v, 1)} {unit}"


def classify_value(vital: str, value, config: dict | None = None):
    """Return (severity, rule_key, threshold_text) for one value; severity 'unknown' when missing."""
    cfg = config or DEFAULT_CONFIG
    spec = cfg['THRESHOLDS'][vital]
    if value is None:
        return 'unknown', None, ''
    for severity in ('critical', 'warning'):
        low, high = spec.get(f'{severity}_low'), spec.get(f'{severity}_high')
        if low is not None and value < low:
            return severity, f"{spec['short']}_low", f"< {low} {spec['unit']} ({severity})"
        if high is not None and value > high:
            return severity, f"{spec['short']}_high", f"> {high} {spec['unit']} ({severity})"
    return 'normal', None, ''


def _detect_trend(vital, points, cfg):
    """points: list of (timestamp, value) ascending. Returns Finding or None."""
    rule = cfg['TRENDS'].get(vital)
    if not rule or len(points) < cfg['TREND_MIN_READINGS']:
        return None
    spec = cfg['THRESHOLDS'][vital]
    sign = 1 if rule['direction'] == 'up' else -1
    first_t, first_v = points[0]
    last_t, last_v = points[-1]
    change = (last_v - first_v) * sign
    if change < rule['min_change']:
        return None
    steps = [(b[1] - a[1]) * sign for a, b in zip(points, points[1:])]
    consistent = sum(1 for s in steps if s >= 0) / len(steps)
    if consistent < cfg['TREND_MIN_CONSISTENCY']:
        return None
    # Robustness against noise: the mean of the last third must have moved by at least 75 % of
    # min_change relative to the mean of the first third (a zig-zag series fails this test).
    k = max(1, len(points) // 3)
    head = sum(v for _, v in points[:k]) / k
    tail = sum(v for _, v in points[-k:]) / k
    if (tail - head) * sign + 1e-9 < 0.75 * rule['min_change']:
        return None
    # Least-squares slope (units per hour) must agree with the direction.
    t0 = first_t
    xs = [(t - t0).total_seconds() / 3600 for t, _ in points]
    ys = [v for _, v in points]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    slope = (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den) if den else 0.0
    if slope * sign <= 0:
        return None
    minutes = max(1, round((last_t - first_t).total_seconds() / 60))
    verb = 'rose' if sign > 0 else 'fell'
    return Finding(
        rule_key=f"{spec['short']}_trend_{rule['direction']}",
        kind='trend', parameter=vital, label=spec['label'], severity='warning',
        value=last_v, value_display=_fmt(last_v, spec['unit']),
        threshold=f"change ≥ {rule['min_change']} {spec['unit']} within {cfg['TREND_WINDOW_MINUTES']} min",
        reason=(f"Worsening trend: {spec['label']} {verb} from {_fmt(first_v, spec['unit'])} to "
                f"{_fmt(last_v, spec['unit'])} over {minutes} min ({len(points)} readings, "
                f"{slope:+.1f} {spec['unit']}/h)."),
    )


def evaluate(latest: dict | None, history: list | None, now: datetime, config: dict | None = None) -> Evaluation:
    """Evaluate the most recent observation (and recent history) for one patient.

    latest:  the newest observation dict or None.
    history: observation dicts (any order) that may include `latest`; used for trends.
    """
    cfg = config or DEFAULT_CONFIG
    ev = Evaluation(status='no_data', evaluated_at=now)
    if not latest:
        ev.explanation = ['No observations recorded yet - monitoring status unknown.']
        ev.vitals = {v: {'label': cfg['THRESHOLDS'][v]['label'], 'unit': cfg['THRESHOLDS'][v]['unit'],
                         'value': None, 'status': 'unknown'} for v in VITALS}
        return ev

    ts = latest['timestamp']
    ev.latest_at = ts
    ev.age_minutes = max(0.0, (now - ts).total_seconds() / 60)
    ev.is_stale = ev.age_minutes > cfg['STALE_AFTER_MINUTES']

    threshold_params = set()
    for vital in VITALS:
        spec = cfg['THRESHOLDS'][vital]
        value = latest.get(vital)
        if value is not None:
            value = float(value) if vital == 'temperature' else int(value)
        severity, rule_key, threshold_text = classify_value(vital, value, cfg)
        ev.vitals[vital] = {'label': spec['label'], 'unit': spec['unit'], 'value': value, 'status': severity}
        if value is None:
            ev.missing.append(spec['label'])
        elif rule_key:
            threshold_params.add(vital)
            direction = 'below' if rule_key.endswith('_low') else 'above'
            ev.findings.append(Finding(
                rule_key=rule_key, kind='threshold', parameter=vital, label=spec['label'],
                severity=severity, value=value, value_display=_fmt(value, spec['unit']),
                threshold=threshold_text,
                reason=(f"{spec['label']} {_fmt(value, spec['unit'])} is {direction} the "
                        f"{'high-priority' if severity == 'critical' else 'warning'} limit "
                        f"({threshold_text.split(' (')[0]})."),
            ))

    # Trends over the recent window (the latest reading included).
    window_start = ts - timedelta(minutes=cfg['TREND_WINDOW_MINUTES'])
    window = sorted((o for o in (history or []) if window_start <= o['timestamp'] <= ts),
                    key=lambda o: o['timestamp'])
    if not window or window[-1]['timestamp'] != ts:
        window.append(latest)
    ev.trend_readings = len(window)
    for vital in cfg['TRENDS']:
        if vital in threshold_params:
            continue  # the threshold finding already covers this parameter
        points = [(o['timestamp'], float(o[vital])) for o in window if o.get(vital) is not None]
        finding = _detect_trend(vital, points, cfg)
        if finding:
            ev.findings.append(finding)
            if ev.vitals[vital]['status'] == 'normal':
                ev.vitals[vital]['status'] = 'trend'

    ev.findings.sort(key=lambda f: (-SEVERITY_RANK[f.severity], f.kind != 'threshold', f.parameter))

    # Overall status + explanation (stale takes precedence: old values are not "current").
    highest = ev.highest_severity
    age = f"{ev.age_minutes:.0f} min ago"
    if ev.is_stale:
        ev.status = 'stale'
        ev.explanation.append(
            f"Data is stale: last observation was {age} (limit {cfg['STALE_AFTER_MINUTES']} min). "
            f"Values below are last-known, not current - obtain a new observation.")
    else:
        ev.status = highest
    for f in ev.findings:
        ev.explanation.append(f.reason)
    if not ev.findings:
        ev.explanation.append('All measured vital signs are within the configured demonstration limits.')
    if ev.missing:
        ev.explanation.append('Not measured in the latest observation: ' + ', '.join(ev.missing) + '.')
    if len(window) < cfg['TREND_MIN_READINGS']:
        ev.explanation.append(
            f"Trend analysis needs at least {cfg['TREND_MIN_READINGS']} readings in "
            f"{cfg['TREND_WINDOW_MINUTES']} min (have {len(window)}).")
    return ev
