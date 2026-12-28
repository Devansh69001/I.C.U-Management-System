"""Fill the official Pitch Pulse template with the ICU monitoring pitch.

    ..\\..\\..\\tools_venv\\Scripts\\python.exe build_deck.py --team "Your Team Name"

* Reads the ORIGINAL template read-only and writes a separate copy
  (ICU_Monitoring_Pitch_Pulse.pptx) next to this script.
* Keeps the five slides, their order, the left panel (slide number, title, team name),
  the guiding questions, the numbered-card style and the dark focus bar.
* Replaces the "participants should cover" guidance with our answers, adds genuine
  application screenshots and puts the speaker script in the notes of each slide.
"""
import argparse
import copy
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

TEMPLATE = Path.home() / "OneDrive" / "Desktop" / "Pitch_Pulse_Deck_Template-2.pptx"
HERE = Path(__file__).resolve().parent
SHOTS = HERE.parent / 'verification' / 'screenshots'
OUT = HERE / 'ICU_Monitoring_Pitch_Pulse.pptx'

NAVY = RGBColor(0x13, 0x21, 0x3C)
ORANGE = RGBColor(0xFF, 0x6B, 0x35)
ORANGE_DARK = RGBColor(0xC2, 0x41, 0x0C)
CARD = RGBColor(0xF3, 0xF4, 0xF6)
TEXT = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x6B, 0x72, 0x80)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BORDER = RGBColor(0xD1, 0xD5, 0xDB)


# ----------------------------------------------------------------------------- helpers
def shape(slide, name):
    for sh in slide.shapes:
        if sh.name == name:
            return sh
    raise KeyError(name)


def remove(slide, *names):
    for n in names:
        el = shape(slide, n)._element
        el.getparent().remove(el)


def set_runs(sh, segments, size=None):
    """Replace text keeping the template's first-run formatting. segments: [(text, {bold, color, italic})]."""
    tf = sh.text_frame
    p = tf.paragraphs[0]
    template_r = copy.deepcopy(p.runs[0]._r)
    for extra in tf.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    for el in list(p._p):  # drop stray pPr duplicates the template carries inside the paragraph
        if el.tag.endswith('}pPr') and el is not p._p[0]:
            p._p.remove(el)
    end = p._p.find('{http://schemas.openxmlformats.org/drawingml/2006/main}endParaRPr')
    for text, fmt in segments:
        r = copy.deepcopy(template_r)
        if end is not None:
            end.addprevious(r)
        else:
            p._p.append(r)
        run = p.runs[-1]
        run.text = text
        f = run.font
        if size:
            f.size = Pt(size)
        if 'bold' in fmt:
            f.bold = fmt['bold']
        if 'italic' in fmt:
            f.italic = fmt['italic']
        if 'color' in fmt:
            f.color.rgb = fmt['color']


def textbox(slide, x, y, w, h, paragraphs, anchor=MSO_ANCHOR.TOP, name=None):
    """paragraphs: list of lists of (text, size, bold, color, italic)."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for i, runs in enumerate(paragraphs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(2)
        for text, size, bold, color, italic in runs:
            r = p.add_run()
            r.text = text
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.italic = italic
            r.font.color.rgb = color
    return tb


def rect(slide, x, y, w, h, fill=CARD, line=None, kind=MSO_SHAPE.RECTANGLE, name=None):
    s = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        s.name = name
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line:
        s.line.color.rgb = line
        s.line.width = Pt(0.75)
    else:
        s.line.fill.background()
    s.shadow.inherit = False
    return s


def card(slide, x, y, w, h, title, body, title_size=12, body_size=11, name=None):
    rect(slide, x, y, w, h, name=name)
    textbox(slide, x + 0.15, y + 0.08, w - 0.3, h - 0.16,
            [[(title, title_size, True, ORANGE_DARK, False)], [(body, body_size, False, TEXT, False)]],
            anchor=MSO_ANCHOR.MIDDLE)


def picture(slide, path, x, y, w):
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), width=Inches(w))
    pic.line.color.rgb = BORDER
    pic.line.width = Pt(0.75)
    return pic


def cropped_screenshot():
    """Crop the sidebar and the lower form area so the alert content is legible on the slide."""
    from PIL import Image
    src = SHOTS / '04_patient_critical_alert.png'
    dst = HERE / 'assets' / 'slide2_patient_alert_cropped.png'
    dst.parent.mkdir(exist_ok=True)
    im = Image.open(src)
    w, h = im.size
    im.crop((int(w * 0.165), 0, w, int(h * 0.80))).save(dst)
    return dst


def move(sh, y=None, h=None, x=None, w=None):
    if x is not None:
        sh.left = Inches(x)
    if y is not None:
        sh.top = Inches(y)
    if w is not None:
        sh.width = Inches(w)
    if h is not None:
        sh.height = Inches(h)


def common(slide, team, label, focus_label, focus_text):
    set_runs(shape(slide, 'Team name'), [(team, {})])
    set_runs(shape(slide, 'Cover label'), [(label, {})])
    set_runs(shape(slide, 'Focus text'), [(focus_label + ' ', {'bold': True, 'color': ORANGE}),
                                          (focus_text, {'bold': False, 'color': WHITE})], size=12)


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text.strip()


def points(slide, items, size=14, card_h=None, y0=None, gap=None):
    """Fill the template's numbered cards (Point N) with [(bold lead, rest)]; optionally re-space them."""
    for i, (lead, rest) in enumerate(items, start=1):
        set_runs(shape(slide, f'Point {i}'), [(lead, {'bold': True}), (rest, {'bold': False})], size=size)
        if card_h is not None:
            y = y0 + (i - 1) * (card_h + gap)
            move(shape(slide, f'Card {i}'), y=y, h=card_h)
            move(shape(slide, f'Point {i}'), y=y, h=card_h)
            move(shape(slide, f'Badge {i}'), y=y + (card_h - 0.36) / 2)
            move(shape(slide, f'Badge number {i}'), y=y + (card_h - 0.36) / 2)


# ----------------------------------------------------------------------------- slides
def slide1(s, team):
    common(s, team, 'THE PROBLEM WE ARE SOLVING', 'Key point:',
           'The gap is not a lack of data - it is turning each new reading into a timely, explained and acknowledged response.')
    points(s, [
        ('Deterioration shows in vital signs, but is hard to act on in time. ',
         'ICU staff watch many beds; abnormal readings are judged manually and alarms rarely say why.'),
        ('Who is affected: ', 'ICU nurses and intensivists, charge nurses overseeing several beds - and patients whose early warning signs are missed.'),
        ('Evidence: ', 'abnormal vital signs often precede in-hospital cardiac arrest, while monitors raise so many false alarms that real ones get tuned out.'),
        ('Current approaches fall short: ', 'device alarms are single-parameter and noisy; early-warning scores (e.g. NEWS2) are manual and intermittent; neither keeps an acknowledgment trail.'),
    ], size=13, card_h=0.62, y0=2.38, gap=0.08)
    stats = [
        ('59.4%', 'of 7,851 adults had ≥1 abnormal vital sign 1-4 h before in-hospital cardiac arrest',
         'Andersen et al., Resuscitation, 2016'),
        ('187 / bed / day', 'audible ICU monitor alarms; 88.8% of 12,671 reviewed arrhythmia alarms were false',
         'Drew et al., PLoS ONE, 2014'),
        ('80 of 98', 'alarm-related sentinel events reported in the US (2009-2012) ended in death',
         'The Joint Commission, Sentinel Event Alert 50, 2013'),
    ]
    w, gap = 2.67, 0.095
    for i, (num, desc, src) in enumerate(stats):
        x = 4.6 + i * (w + gap)
        rect(s, x, 5.2, w, 1.12, fill=WHITE, line=BORDER, name=f'Evidence {i + 1}')
        textbox(s, x + 0.12, 5.26, w - 0.24, 1.02, [
            [(num, 18, True, ORANGE_DARK, False)],
            [(desc, 10, False, TEXT, False)],
            [(src, 10, False, MUTED, True)],
        ])
    notes(s, NOTES[1])


def slide2(s, team):
    common(s, team, 'WHAT WE BUILT - A WORKING PROTOTYPE', 'Status:',
           'Implemented and tested end-to-end. Monitoring is simulated: readings are entered or generated - no bedside device is connected yet.')
    for i in range(1, 6):
        remove(s, f'Card {i}', f'Badge {i}', f'Badge number {i}', f'Point {i}')
    steps = ['Observation', 'Validate', 'Evaluate', 'Alert', 'Notify', 'Acknowledge', 'Resolve']
    w = 8.2 / len(steps)
    for i, step in enumerate(steps):
        kind = MSO_SHAPE.PENTAGON if i == 0 else MSO_SHAPE.CHEVRON
        c = rect(s, 4.6 + i * w, 2.4, w + (0.06 if i < len(steps) - 1 else 0), 0.5, fill=NAVY if i % 2 == 0 else ORANGE_DARK, kind=kind, name=f'Flow {i + 1}')
        tf = c.text_frame
        tf.word_wrap = False  # keep each step on one line (labels are shorter than the shape)
        tf.margin_left = tf.margin_right = 0
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = step
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = WHITE
    picture(s, cropped_screenshot(), 4.6, 3.1, 4.6)
    textbox(s, 4.6, 5.92, 4.6, 0.4, [[(
        'Real screenshot: synthetic demo patient seconds after a nurse records SpO2 87 % - status, '
        'reason, alert toasts and trend update together.', 10, False, MUTED, True)]])
    cards = [
        ('Explainable early-warning engine', 'Validates input, checks configurable limits and 2-hour trends, and states the exact reason, e.g. "SpO2 87 % < 90 %".'),
        ('Database-backed alert lifecycle', 'One alert per rule per patient: repeats update it, escalation re-opens it; acknowledge / resolve with full event history.'),
        ('Audible + visual notification', 'Distinct warning and high-priority sounds, played once per new alert; mute, autoplay handling and visual fallback.'),
    ]
    for i, (t, b) in enumerate(cards):
        card(s, 9.4, 3.1 + i * 0.99, 3.4, 0.91, t, b, title_size=12, body_size=11, name=f'Feature {i + 1}')
    notes(s, NOTES[2])


def slide3(s, team):
    common(s, team, 'HOW WE COMPARE - FAIRLY', 'Evidence:',
           '54 automated tests and 17/17 browser checks verify the rules, de-duplication and sound policy - functional evidence, not clinical outcomes.')
    set_runs(shape(s, 'Note'), [(
        'We do not claim that monitoring, alerts or AI are new. Our contribution is explainability, '
        'de-duplication and an accountable alert workflow - shown working, not just described.', {})])
    for i in range(1, 6):
        remove(s, f'Card {i}', f'Badge {i}', f'Badge number {i}', f'Point {i}')
    rows = [
        ('Approach', 'Strengths', 'Gap we address'),
        ('Bedside monitor alarms', 'Continuous, real-time, certified devices',
         'Mostly single-parameter limits; high false-alarm burden; little explanation or shared acknowledgment record'),
        ('Early-warning scores (e.g. NEWS2) on paper / EHR', 'Validated, simple, widely adopted',
         'Manual and intermittent; trends and escalation depend on staff recalculating'),
        ('Commercial surveillance / predictive platforms', 'Integrated data, risk scores, central views',
         'Typically enterprise licensing and integration; scores can be less transparent at the bedside'),
        ('Our prototype', 'Explains rule, value and limit; de-duplicated, escalating alerts; audit trail; low-cost open stack',
         'Not clinically validated; no device integration yet'),
    ]
    tbl = s.shapes.add_table(len(rows), 3, Inches(4.6), Inches(2.38), Inches(8.2), Inches(2.85)).table
    tbl.columns[0].width = Inches(2.05)
    tbl.columns[1].width = Inches(2.95)
    tbl.columns[2].width = Inches(3.2)
    tbl.rows[0].height = Inches(0.33)
    for r in range(1, len(rows)):
        tbl.rows[r].height = Inches(0.63)
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            cell = tbl.cell(r, c)
            cell.margin_left = cell.margin_right = Inches(0.08)
            cell.margin_top = cell.margin_bottom = Inches(0.04)
            cell.fill.solid()
            if r == 0:
                cell.fill.fore_color.rgb = NAVY
            elif r == len(rows) - 1:
                cell.fill.fore_color.rgb = RGBColor(0xFF, 0xED, 0xE3)
            else:
                cell.fill.fore_color.rgb = CARD if r % 2 else WHITE
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            run = p.add_run()
            run.text = val
            run.font.size = Pt(11)
            run.font.bold = r == 0 or c == 0
            run.font.color.rgb = WHITE if r == 0 else (ORANGE_DARK if (r == len(rows) - 1 and c == 0) else TEXT)
    card(s, 4.6, 5.42, 4.03, 0.9, 'The gap we target',
         'A lightweight layer that turns each observation into an explained, de-duplicated, acknowledged alert.',
         name='Gap card')
    card(s, 8.77, 5.42, 4.03, 0.9, 'Rule engine, not ML',
         'Implemented: transparent thresholds + trend rules. An ML anomaly model is future work, to be validated on real data.',
         name='Engine card')
    notes(s, NOTES[3])


def slide4(s, team):
    common(s, team, 'BUILT, TESTED - AND WHAT IT STILL NEEDS', 'Feasibility:',
           'Runs today on a laptop with open-source tools (Python, Django, MySQL); no paid services or special hardware needed for a pilot.')
    for i in range(1, 6):
        remove(s, f'Card {i}', f'Badge {i}', f'Badge number {i}', f'Point {i}')
    layers = [
        ('Browser', 'Bootstrap UI, Chart.js trends, alert notifier with local sounds'),
        ('Django views + REST API', 'Login on every page/API, roles, CSRF, JWT endpoints'),
        ('Monitoring service', 'Validation, thresholds, trends, alert lifecycle (engine.py)'),
        ('MySQL 8', 'VitalReading, Alert, AlertEvent audit trail'),
    ]
    textbox(s, 4.6, 2.38, 3.7, 0.25, [[('ARCHITECTURE (IMPLEMENTED)', 10, True, MUTED, False)]])
    for i, (t, b) in enumerate(layers):
        y = 2.7 + i * 0.92
        box = rect(s, 4.6, y, 3.7, 0.72, fill=NAVY if i != 2 else ORANGE_DARK, name=f'Layer {i + 1}')
        textbox(s, 4.75, y + 0.06, 3.4, 0.6, [[(t, 12, True, WHITE, False)], [(b, 10, False, WHITE, False)]],
                anchor=MSO_ANCHOR.MIDDLE)
        if i < len(layers) - 1:
            arrow = rect(s, 6.33, y + 0.74, 0.24, 0.16, fill=MUTED, kind=MSO_SHAPE.DOWN_ARROW, name=f'Arrow {i + 1}')
    stats = [('54', 'automated tests pass (isolated test DB)'), ('17/17', 'browser end-to-end checks incl. sound'),
             ('0', 'existing records lost: additive migrations + backups')]
    for i, (n, d) in enumerate(stats):
        x = 8.55 + i * 1.44
        rect(s, x, 2.38, 1.36, 1.0, fill=WHITE, line=BORDER, name=f'Proof {i + 1}')
        textbox(s, x + 0.08, 2.42, 1.2, 0.92, [[(n, 18, True, ORANGE_DARK, False)], [(d, 10, False, TEXT, False)]])
    cards = [
        ('Technical risks', 'No live device feed yet (needs an HL7/FHIR gateway); browser autoplay rules (handled); 5-second polling must become push at scale.'),
        ('Privacy & security', 'Fixed an open patient API: login now required everywhere; role-based actions, CSRF, secrets in .env, synthetic demo data only.'),
        ('Clinical validation needed', 'Thresholds are demonstration values. Clinicians must set them; retrospective and silent-mode evaluation with ethics approval first.'),
    ]
    for i, (t, b) in enumerate(cards):
        card(s, 8.55, 3.5 + i * 0.96, 4.25, 0.88, t, b, title_size=12, body_size=10, name=f'Risk {i + 1}')
    notes(s, NOTES[4])


def slide5(s, team):
    common(s, team, 'IMPACT, PATH TO A PILOT AND SCALE', 'Our ask:',
           'Clinical mentors and a partner ICU for a supervised, silent-mode evaluation of the prototype.')
    points(s, [
        ('Users & benefit: ', 'nurses and intensivists get one prioritised, explained list of who needs attention now. Effect on outcomes must be measured, not assumed.'),
        ('Prospective buyers: ', 'small and mid-size hospitals and step-down units without enterprise surveillance systems; hospital IT and biomedical teams.'),
        ('Business model (hypothesis): ', 'per-bed annual subscription or on-premise licence plus integration and support - to be validated with buyers.'),
        ('Pilot strategy: ', 'clinician threshold review, then replay on anonymised data, then a silent shadow pilot in one unit compared with existing alarms.'),
        ('Scale & next milestones: ', 'HL7/FHIR device and EHR integration, push notifications, multi-unit views, and an ML anomaly model tested against the rules.'),
    ], size=13)
    notes(s, NOTES[5])


NOTES = {
1: """[~1 min 15 s] SLIDE 1 - PROBLEM
In an ICU, a patient rarely deteriorates without warning. A large US registry study, Andersen and colleagues in Resuscitation, found that almost six in ten adults had at least one abnormal vital sign one to four hours before an in-hospital cardiac arrest.
So the data is there. The problem is acting on it in time. Nurses watch several beds, and the monitors around them are very noisy: a UCSF study by Drew and colleagues counted 187 audible alarms per ICU bed per day, and almost 89 per cent of the arrhythmia alarms they reviewed were false. The Joint Commission has linked alarm failures to patient deaths.
Early-warning scores such as NEWS2 help, but they are calculated by hand, at intervals, and nobody records who saw an alert and what they did.
These statistics are from published research, not from our product. The gap we address: turn every new reading into a timely, explained, acknowledged response.""",
2: """[~1 min, then ~2 min live demo] SLIDE 2 - SOLUTION
We built a working prototype on top of our hospital ICU management system. When a nurse records an observation, the server validates it, saves it to the database, and a rule-based early-warning engine evaluates it against configurable limits and against the last two hours of history.
If something is wrong, the system raises an alert that says exactly why - for example, SpO2 87 per cent is below the high-priority limit of 90. Repeated readings update the same alert instead of flooding staff; a worsening alert escalates and notifies again.
Every new alert appears on screen and plays a short local sound - one pattern for warnings, a more urgent one for high priority. Staff acknowledge and resolve alerts, and every step is kept in an audit history.
LIVE DEMO (switch to browser): dashboard -> Meera Demo (stable) -> enter HR 118, SpO2 87 -> point at status, reason, sound, toast -> Acknowledge -> refresh to show it persisted -> show Kavya (trend) and Arjun (stale).
Be explicit: the monitoring is simulated - readings are entered or generated; no bedside device is connected.""",
3: """[~1 min] SLIDE 3 - COMPETITION
We are not claiming that patient monitoring or alarms are new. Bedside monitors are continuous and certified, but their alarms are mostly single-parameter and noisy. Early-warning scores like NEWS2 are validated and simple, but manual and intermittent. Commercial surveillance and predictive platforms exist, but typically need enterprise licensing and integration, and their scores can be hard to interpret at the bedside.
Our difference is narrow and concrete: every alert names the rule, the value, the limit and the observation that triggered it; alerts are de-duplicated and escalated by policy; and acknowledgment is recorded. It runs on an open, low-cost stack.
Our engine is rule-based, not machine learning. An ML anomaly model is future work and would have to be validated on real data before we claim anything for it. Our evidence today is functional testing - 54 automated tests and 17 browser checks - not clinical outcomes.""",
4: """[~1 min] SLIDE 4 - FEASIBILITY
This is real, running software: a browser interface, Django views and a REST API, a separate monitoring service, and a MySQL database that stores readings, alerts and the alert event history.
We verified it with 54 automated tests on an isolated test database and 17 browser checks, including that new alerts play the right sound, old ones never replay, mute works, and visual alerts survive if audio is blocked. Database changes were additive and backed up; no existing records were lost.
During the upgrade we found and fixed a real security gap - the patient API was readable without login. Now every page and API requires authentication, with role checks and CSRF protection.
The honest risks: there is no live device feed yet, the thresholds are demonstration values, and nothing here is clinically validated. That requires clinicians, anonymised data and ethics approval.""",
5: """[~50 s] SLIDE 5 - IMPACT
Our users are ICU nurses and intensivists who need one prioritised, explained view of who needs attention now. Our likely buyers are small and mid-size hospitals and step-down units that cannot afford enterprise surveillance platforms.
The business model is a hypothesis we still have to test: a per-bed subscription or on-premise licence with integration support.
Our path is deliberately careful: clinicians review the thresholds, we replay anonymised historical data, then run a silent shadow pilot in one unit where staff do not see alerts, and compare against existing alarms.
After that: device and EHR integration through HL7 or FHIR, push notifications, multi-unit views, and an experimental ML model measured against the rule engine.
Our ask today is clinical mentorship and a partner ICU for that evaluation. Thank you.""",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--team', default='[Add team name]')
    args = ap.parse_args()
    prs = Presentation(str(TEMPLATE))  # opened read-only; saved under a new name below
    builders = [slide1, slide2, slide3, slide4, slide5]
    assert len(prs.slides) == 5
    for s, build in zip(prs.slides, builders):
        build(s, args.team)
    prs.save(str(OUT))
    print(OUT)


if __name__ == '__main__':
    main()
