"""Rule-based field SUGGESTIONS from extracted text (not machine learning, not inference).

Every suggestion is a literal span copied from the document text, labelled unverified, and shown
next to the original for a clinician to confirm or correct. Nothing here guesses a diagnosis,
allergy or medication that is not written in the text; ambiguous values are flagged for review.
"""
import re
from datetime import date

TYPE_KEYWORDS = {
    'discharge_summary': ['discharge summary', 'date of discharge', 'discharged on', 'course in hospital',
                          'condition at discharge', 'discharge medications'],
    'lab_report': ['laboratory', 'lab report', 'haemoglobin', 'hemoglobin', 'reference range', 'reference',
                   'creatinine', 'wbc', 'platelet', 'specimen', 'pathology'],
    'prescription': ['prescription', 'rx', 'tab.', 'tab ', 'cap.', 'inj.', 'syp.', 'twice daily', 'once daily',
                     'bd', 'tds', 'od '],
    'diagnostic_report': ['radiology', 'x-ray', 'ct scan', 'mri', 'ultrasound', 'impression', 'echocardiography',
                          'ecg'],
    'referral': ['referral', 'referred to', 'kindly see', 'refer'],
}

LAB_TESTS = ['haemoglobin', 'hemoglobin', 'hb', 'wbc', 'white cell count', 'platelets', 'platelet count',
             'creatinine', 'urea', 'sodium', 'potassium', 'glucose', 'blood sugar', 'crp', 'bilirubin',
             'troponin', 'lactate', 'hba1c', 'inr', 'albumin']

SECTION_HEADERS = {
    'diagnoses': r'(?:final\s+|provisional\s+|primary\s+)?diagnos(?:is|es)',
    'allergies': r'(?:known\s+)?allerg(?:y|ies)',
    'medications': r'(?:discharge\s+)?(?:medications?|medicines|rx|treatment\s+advised)',
}
MED_LINE = re.compile(r'^\s*(?:\d+[.)]\s*)?(tab|tablet|cap|capsule|inj|injection|syp|syrup|neb|drops?)\b[.\s]',
                      re.IGNORECASE)
MONTHS = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct',
                                      'nov', 'dec'], start=1)}


def classify(text):
    lowered = text.lower()
    scores = {}
    for doc_type, words in TYPE_KEYWORDS.items():
        hits = [w for w in words if w in lowered]
        if hits:
            scores[doc_type] = hits
    if not scores:
        return {'value': 'other', 'evidence': [], 'confidence': 'none'}
    best = max(scores, key=lambda k: len(scores[k]))
    n = len(scores[best])
    tied = [k for k, v in scores.items() if len(v) == n and k != best]
    return {'value': best, 'evidence': scores[best][:6],
            'confidence': 'ambiguous' if tied else ('keyword match' if n >= 2 else 'weak')}


def find_dates(text):
    """Return candidate dates as dicts {iso, raw, ambiguous}. dd/mm/yyyy is assumed (India), but a
    date whose day and month are both <= 12 is flagged as ambiguous."""
    found = []
    for m in re.finditer(r'\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b', text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            found.append({'iso': date(y, mo, d).isoformat(), 'raw': m.group(0), 'ambiguous': d <= 12 and mo <= 12 and d != mo})
        except ValueError:
            continue
    for m in re.finditer(r'\b(\d{4})-(\d{2})-(\d{2})\b', text):
        try:
            found.append({'iso': date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(),
                          'raw': m.group(0), 'ambiguous': False})
        except ValueError:
            continue
    for m in re.finditer(r'\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\b', text):
        mo = MONTHS.get(m.group(2).lower())
        if mo:
            try:
                found.append({'iso': date(int(m.group(3)), mo, int(m.group(1))).isoformat(), 'raw': m.group(0),
                              'ambiguous': False})
            except ValueError:
                continue
    seen, out = set(), []
    for f in found:
        if f['iso'] not in seen:
            seen.add(f['iso'])
            out.append(f)
    return out[:5]


def _norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def identity_check(text, patient, known_ids=()):
    """Compare identifiers written in the document with the SELECTED patient. Never used to pick or
    change the patient automatically - it only warns the reviewer.

    `known_ids` (other patients' IDs on file) lets the check notice another patient's identifier
    anywhere in the text even when OCR garbled the label (e.g. "Patient D:" for "Patient ID:")."""
    flat = _norm(text)
    pid = _norm(patient.patient_id)
    first, last = _norm(patient.first_name), _norm(patient.last_name)
    result = {'patient_id_found': bool(pid) and pid in flat,
              'name_found': bool(first) and first in flat and (not last or last in flat),
              'other_ids': []}
    for m in re.finditer(r'(?:patient\s*i?d|uhid|mrn|reg(?:istration)?\s*no)[\s:.#-]*([A-Z0-9][A-Z0-9-]{3,})',
                         text, re.IGNORECASE):
        cand = m.group(1)
        if _norm(cand) != pid and cand not in result['other_ids']:
            result['other_ids'].append(cand)
    for other in known_ids:
        n = _norm(other)
        if len(n) >= 5 and n != pid and n in flat and other not in result['other_ids']:
            result['other_ids'].append(other)
    if result['patient_id_found']:
        result['status'] = 'match'
    elif result['other_ids']:
        result['status'] = 'mismatch'
    elif result['name_found']:
        result['status'] = 'name_only'
    else:
        result['status'] = 'not_found'
    return result


def _section(lines, header_regex):
    """Lines following 'Header:' up to the next blank line / next header (max 6 lines)."""
    out = []
    pattern = re.compile(r'^\s*' + header_regex + r'\s*[:\-]\s*(.*)$', re.IGNORECASE)
    stop = re.compile(r'^\s*[A-Za-z][A-Za-z /]{2,40}:\s*', re.IGNORECASE)
    for i, line in enumerate(lines):
        m = pattern.match(line)
        if not m:
            continue
        if m.group(1).strip():
            out.append(m.group(1).strip())
        for nxt in lines[i + 1:i + 7]:
            if not nxt.strip() or stop.match(nxt):
                break
            out.append(nxt.strip())
        break
    return out


def lab_results(lines):
    out = []
    num = r'(\d+(?:\.\d+)?)'
    for line in lines:
        low = line.lower()
        for test in LAB_TESTS:
            m = re.search(r'\b' + re.escape(test) + r'\b[^\d\n]{0,25}' + num + r'\s*([a-zA-Z/%^0-9.]*)', low)
            if m:
                out.append({'line': line.strip(), 'test': test, 'value': m.group(1), 'unit': m.group(2)})
                break
    return out[:15]


def suggest(text, patient, known_ids=()):
    lines = [ln for ln in (text or '').splitlines()]
    meds = [ln.strip() for ln in lines if MED_LINE.match(ln)]
    section_meds = _section(lines, SECTION_HEADERS['medications'])
    return {
        'unverified': True,
        'document_type': classify(text or ''),
        'dates': find_dates(text or ''),
        'identity': identity_check(text or '', patient, known_ids),
        'diagnoses': _section(lines, SECTION_HEADERS['diagnoses']),
        'allergies': _section(lines, SECTION_HEADERS['allergies']),
        'medications': list(dict.fromkeys(section_meds + meds))[:12],
        'lab_results': lab_results(lines),
    }
