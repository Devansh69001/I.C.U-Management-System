"""Build CarePulse_PPT_Content.pdf (slide-by-slide content guide for the Canva deck).

    ..\\..\\..\\tools_venv\\Scripts\\python.exe build_pdf.py
Renders HTML to PDF with the locally installed Microsoft Edge (Playwright); embeds real
application screenshots (fictional demo data).
"""
import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
SHOTS = HERE.parent / 'verification'
OUT_PDF = HERE / 'CarePulse_PPT_Content.pdf'
OUT_HTML = HERE / 'CarePulse_PPT_Content.html'


def img(rel, height=230, position='top'):
    data = base64.b64encode((SHOTS / rel).read_bytes()).decode()
    return (f'<figure><img src="data:image/png;base64,{data}" style="height:{height}px;object-position:center {position}">'
            f'<figcaption>Screenshot: <code>deliverables/verification/{rel}</code> (fictional demo data)</figcaption></figure>')


CSS = """
@page { size: A4; margin: 16mm 15mm 16mm 15mm; }
* { box-sizing: border-box; }
body { font-family: 'Segoe UI', Calibri, Arial, sans-serif; color: #1d2733; font-size: 10.6pt; line-height: 1.42; margin: 0; }
h1 { font-size: 26pt; margin: 0 0 4px; color: #08427d; letter-spacing: -.01em; }
h2 { font-size: 16pt; margin: 0 0 2px; color: #08427d; }
h3 { font-size: 11.5pt; margin: 12px 0 4px; color: #c2410c; text-transform: uppercase; letter-spacing: .04em; }
p { margin: 4px 0; }
ul, ol { margin: 4px 0 4px 18px; padding: 0; }
li { margin: 2px 0; }
.cover { height: 250mm; display: flex; flex-direction: column; justify-content: center; }
.cover .brand { font-size: 13pt; color: #c2410c; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
.cover .sub { font-size: 14pt; color: #3f4f63; margin-top: 6px; }
.box { border: 1px solid #dde3ea; border-radius: 8px; padding: 10px 12px; margin: 10px 0; background: #f8fafc; }
.note { border-left: 4px solid #c2410c; background: #fff7ed; padding: 8px 12px; margin: 10px 0; border-radius: 4px; }
.honest { border-left: 4px solid #08427d; background: #eef4fb; padding: 8px 12px; margin: 10px 0; border-radius: 4px; }
.slide { page-break-before: always; }
.slide-head { display: flex; align-items: baseline; gap: 12px; border-bottom: 3px solid #08427d; padding-bottom: 6px; margin-bottom: 8px; }
.num { font-size: 30pt; font-weight: 800; color: #ff6b35; line-height: 1; }
.q { font-style: italic; color: #c2410c; font-weight: 600; margin: 2px 0 6px; }
.headline { font-size: 13pt; font-weight: 700; margin: 6px 0 8px; }
table { width: 100%; border-collapse: collapse; margin: 6px 0; font-size: 9.6pt; }
th { background: #13213c; color: #fff; text-align: left; padding: 5px 7px; }
td { border-bottom: 1px solid #dde3ea; padding: 5px 7px; vertical-align: top; }
tr.us td { background: #fff1e8; font-weight: 600; }
.stats { display: flex; gap: 8px; margin: 6px 0; }
.stat { flex: 1; border: 1px solid #dde3ea; border-radius: 8px; padding: 8px; background: #fff; }
.stat b { display: block; font-size: 17pt; color: #c2410c; }
.stat small { color: #5b6878; font-style: italic; display: block; margin-top: 3px; }
figure { margin: 8px 0; }
figure img { width: 100%; object-fit: cover; border: 1px solid #c9d1db; border-radius: 6px; display: block; }
figcaption { font-size: 8.4pt; color: #5b6878; margin-top: 2px; }
.notes { background: #f3f4f6; border-radius: 8px; padding: 8px 12px; margin-top: 10px; font-size: 9.8pt; }
.notes b { color: #13213c; }
.flow { display: flex; flex-wrap: wrap; gap: 4px; margin: 6px 0; }
.flow span { background: #13213c; color: #fff; padding: 4px 8px; border-radius: 4px; font-size: 9pt; font-weight: 600; }
.flow span:nth-child(even) { background: #c2410c; }
.two { display: flex; gap: 12px; } .two > div { flex: 1; }
.tag { display: inline-block; font-size: 8pt; font-weight: 700; padding: 1px 6px; border-radius: 10px; margin-left: 4px; vertical-align: middle; }
.t-impl { background: #e7f5ec; color: #1e6b34; } .t-sim { background: #fff4dc; color: #8a5300; } .t-plan { background: #eef0f3; color: #3f4f63; }
code { font-size: 8.6pt; }
.avoid li { color: #8a1c14; }
"""

HTML = f"""<!doctype html><html><head><meta charset="utf-8"><title>CarePulse - PPT content</title><style>{CSS}</style></head><body>

<section class="cover">
  <div class="brand">Pitch content guide · 5 slides</div>
  <h1>CarePulse</h1>
  <div class="sub">Centralized Hospital Intelligence Platform<br>Slide-by-slide content for the Canva presentation</div>
  <div class="box" style="margin-top:22px">
    <b>How to use this document</b>
    <ul>
      <li>One section per slide: heading, guiding question, on-slide content, suggested visual, and short speaker notes.</li>
      <li>Labels used: <span class="tag t-impl">IMPLEMENTED</span> working and tested in the prototype ·
          <span class="tag t-sim">SIMULATED / SYNTHETIC</span> demo data, no real patients or devices ·
          <span class="tag t-plan">PLANNED</span> future work, not built.</li>
      <li>Statistics on Slide 1 come from published research and describe the problem. They are not results from CarePulse.</li>
      <li>All screenshots are genuine captures of the running prototype using fictional demonstration patients.</li>
    </ul>
  </div>
  <div class="honest"><b>Suggested flow (7 minutes):</b> Slide 1 problem (1:15) → Slide 2 solution (1:00) → live demo (2:00) →
    Slide 3 differentiation (1:00) → Slide 4 feasibility (1:00) → Slide 5 impact (0:45).</div>
</section>

<!-- =============================== SLIDE 1 =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">01</span><h2>Problem Statement &amp; Need Identification</h2></div>
  <div class="q">What problem are you solving, and why does it matter?</div>
  <div class="headline">In many hospitals a patient's story is scattered, so warning signs and history are missed when they matter most.</div>

  <h3>The problem</h3>
  <ul>
    <li>Patient information is fragmented across paper files, scanned reports, prescriptions, lab slips, registers and disconnected software.</li>
    <li>In the ICU, deterioration often shows first in vital signs, but checks are manual and alarms rarely explain <i>why</i> they fired.</li>
    <li>Staff responses (who saw an alert, when, and what was done) are often not recorded, so handovers rely on memory.</li>
  </ul>
  <h3>Who is affected</h3>
  <ul>
    <li>Nurses and doctors in smaller, resource-constrained and government hospitals</li>
    <li>Hospital administrators who lack operational visibility</li>
    <li>Patients, whose history (allergies, prior diagnoses) may be missing at the bedside</li>
  </ul>
  <h3>Evidence (published research, not our results)</h3>
  <div class="stats">
    <div class="stat"><b>59.4%</b>of 7,851 adults had at least one abnormal vital sign 1–4 h before in-hospital cardiac arrest<small>Andersen et al., Resuscitation, 2016</small></div>
    <div class="stat"><b>187 / bed / day</b>audible ICU monitor alarms; 88.8% of 12,671 reviewed arrhythmia alarms were false<small>Drew et al., PLoS ONE, 2014</small></div>
    <div class="stat"><b>80 of 98</b>alarm-related sentinel events reported in the US (2009–2012) ended in death<small>The Joint Commission, Sentinel Event Alert 50, 2013</small></div>
  </div>
  <h3>Limitations of current approaches</h3>
  <ul>
    <li>Bedside alarms are mostly single-parameter, noisy and unexplained.</li>
    <li>Manual early-warning scores (e.g. NEWS2) are calculated intermittently.</li>
    <li>Paper and scanned records are not searchable and not linked to the patient's live status.</li>
  </ul>
  <div class="note"><b>Key line for the slide:</b> The data exists. The problem is bringing it together and turning it into a timely, explained and accountable response.</div>
  <div class="notes"><b>Speaker notes:</b> Abnormal vital signs often appear hours before a cardiac arrest, so the warning is usually there. The problem is that information sits in different places, alarms are noisy and unexplained, and nobody records who responded. These statistics come from published research, not from our product.</div>
</section>

<!-- =============================== SLIDE 2 =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">02</span><h2>Proposed Solution &amp; Approach</h2></div>
  <div class="q">What is your idea, and how do you intend to address the problem?</div>
  <div class="headline">CarePulse: one secure record per patient, plus explainable ICU monitoring and an accountable response workflow.</div>
  <div class="two">
    <div>
      <h3>What we built <span class="tag t-impl">IMPLEMENTED</span></h3>
      <ol>
        <li><b>Patient record hub:</b> one profile bringing together demographics, allergies, diagnoses, prescriptions, treatment plans, admissions, documents, alerts and a chronological timeline.</li>
        <li><b>Document intake with local OCR:</b> scanned PDFs and images are read on the hospital's own computer. Values stay <i>unverified</i> until a nurse or doctor checks them against the original and confirms.</li>
        <li><b>Explainable ICU monitoring:</b> every reading is checked against configurable limits and 2-hour trends, and the system states the exact reason.</li>
        <li><b>Alert response workflow:</b> de-duplicated alerts, escalation, acknowledge and resolve, audible notifications, and a full audit trail.</li>
        <li><b>Shift handover:</b> a summary built from records, signed by one clinician and confirmed by another.</li>
      </ol>
    </div>
    <div>
      <h3>Workflow (draw as a diagram)</h3>
      <div class="flow"><span>Document / observation</span><span>Validation</span><span>Patient record</span><span>Explained alert</span><span>Staff response</span><span>Audit trail</span><span>Operations dashboard</span></div>
      {img('screenshots_records/04_document_review.png', 250)}
    </div>
  </div>
  {img('screenshots_records/02_patient_record.png', 230)}
  <div class="honest"><b>Honesty line for the slide:</b> Working prototype <span class="tag t-sim">SIMULATED / SYNTHETIC</span> Monitoring readings are entered or simulated; no bedside device is connected. All demo patients are fictional.</div>
  <div class="notes"><b>Speaker notes:</b> We built a working prototype on our hospital management system. Paper and scanned records become one searchable patient record. OCR runs locally, but a clinician must confirm every value. Every new reading is evaluated, and if something is wrong the system says exactly why. Staff acknowledge and resolve alerts, and everything is audited. Then switch to the live demo.</div>
</section>

<!-- =============================== DEMO PAGE =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">▶</span><h2>Live demo script (≈ 2 minutes, between Slides 2 and 3)</h2></div>
  <ol>
    <li><b>Nurse → Patient records:</b> search “Rohan Demo”. Two records appear, flagged as same name and possible duplicate. <i>Records are never auto-merged.</i></li>
    <li><b>Open DEMO-ICU-002:</b> the penicillin allergy is traced to a confirmed scanned discharge summary from another (fictional) hospital.</li>
    <li><b>Upload Kavya's scanned lab report:</b> local OCR runs in about 1.5 s, the identity check matches, and the suggestions are unverified. Fix an OCR error (e.g. potassium “34” should be 3.4), tick “checked against original”, then confirm.</li>
    <li><b>ICU command centre → Meera:</b> enter SpO₂ 87, HR 118. A critical alert appears with its reason, the sound plays once, and you acknowledge it.</li>
    <li><b>Deterioration timeline:</b> abnormal reading → alert → escalation → acknowledgment, each with staff name and time.</li>
    <li><b>Admin:</b> operations overview, then the record access audit.</li>
  </ol>
  <div class="two">
    <div>{img('screenshots_records/05_identity_mismatch.png', 220)}</div>
    <div>{img('screenshots_roles/06_nurse_patient_critical.png', 220)}</div>
  </div>
  {img('screenshots_records/06_deterioration_timeline.png', 300, '22%')}
  <div class="honest">Before presenting, run <code>python manage.py seed_icu_demo --refresh</code>, click <b>Enable sound</b>, and check that the sound is audible on the presentation laptop.</div>
</section>

<!-- =============================== SLIDE 3 =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">03</span><h2>Competitive Analysis &amp; Technical Differentiation</h2></div>
  <div class="q">How is your approach different from existing alternatives?</div>
  <table>
    <tr><th style="width:24%">Approach</th><th style="width:28%">Strength</th><th>Gap CarePulse addresses</th></tr>
    <tr><td>Paper files and scanned PDFs</td><td>Familiar, cheap</td><td>Not searchable; not linked to the patient's live status</td></tr>
    <tr><td>Bedside monitor alarms</td><td>Real-time, certified devices</td><td>Single-parameter, noisy, no shared acknowledgment record</td></tr>
    <tr><td>Early-warning scores on paper / EHR (e.g. NEWS2)</td><td>Validated, simple</td><td>Manual and intermittent</td></tr>
    <tr><td>Enterprise EHR / surveillance platforms</td><td>Comprehensive</td><td>Costly and integration-heavy for small hospitals</td></tr>
    <tr class="us"><td>CarePulse (prototype)</td><td>Record hub + explained alerts + audit trail on a low-cost open stack</td><td>Not yet clinically validated; no device or EHR integration yet</td></tr>
  </table>
  <h3>What is genuinely different</h3>
  <ul>
    <li><b>Explainability:</b> every alert names the measured value, the limit or trend, and the time.</li>
    <li><b>Human-in-the-loop data capture:</b> OCR suggests, a clinician confirms, and the original stays linked. Missing information is never shown as “normal” or “no allergies”.</li>
    <li><b>Safe identity handling:</b> a warning appears if a document names a different patient. Possible duplicate records are flagged for human review and never auto-merged.</li>
    <li><b>Accountability:</b> who acknowledged, resolved, viewed or confirmed what, and when.</li>
    <li><b>Runs locally:</b> OCR uses Windows' built-in engine, so no cloud service or paid OCR is needed.</li>
  </ul>
  {img('screenshots_records/01_search_duplicates.png', 200)}
  <div class="note"><b>Key line:</b> We don't claim that monitoring, OCR or alerts are new. Our contribution is combining them into one explainable, auditable workflow for hospitals that cannot afford enterprise systems.</div>
  <div class="honest"><b>Engine type:</b> rule-based thresholds and trend rules, <u>not machine learning</u> <span class="tag t-plan">ML = PLANNED</span></div>
  <div class="notes"><b>Speaker notes:</b> Be fair about alternatives. Our difference is narrow and concrete: explainability, human-confirmed records, safe identity handling and accountability, on a stack a small hospital can run.</div>
</section>

<!-- =============================== SLIDE 4 =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">04</span><h2>Feasibility &amp; Implementation Strategy</h2></div>
  <div class="q">How could your idea be translated into a practical solution?</div>
  <div class="two">
    <div>
      <h3>Architecture <span class="tag t-impl">IMPLEMENTED</span></h3>
      <div class="flow" style="flex-direction:column">
        <span>Browser UI · Bootstrap, Chart.js, local alert sounds</span>
        <span>Django web app + REST API · role-based access</span>
        <span>Monitoring engine · document intake &amp; OCR · timeline · handover</span>
        <span>MySQL database + private document store</span>
      </div>
      <h3>Evidence it works (functional, not clinical)</h3>
      <div class="stats">
        <div class="stat"><b>107</b>automated tests pass (isolated test database)</div>
        <div class="stat"><b>80</b>browser checks pass across admin, doctor and nurse</div>
      </div>
      <ul>
        <li>Local OCR read a scanned PDF in about 1.5 s on a standard laptop.</li>
        <li>Existing hospital records were preserved; database changes were additive and backed up.</li>
      </ul>
    </div>
    <div>
      <h3>Security and privacy built in</h3>
      <ul>
        <li>Login and role checks enforced on the server for every page and API</li>
        <li>Uploads checked by extension <i>and</i> file content</li>
        <li>Private files with no public links</li>
        <li>Every view, upload and confirmation logged</li>
      </ul>
      <h3>Risks we acknowledge</h3>
      <ul>
        <li>No live device or EHR feed yet; needs HL7/FHIR integration <span class="tag t-plan">PLANNED</span></li>
        <li>Thresholds and response targets are <b>demonstration values</b> that clinicians must set</li>
        <li>OCR makes mistakes on poor scans and handwriting, so human confirmation is mandatory</li>
        <li>Single-hospital today; multi-hospital design documented, not built <span class="tag t-plan">PLANNED</span></li>
      </ul>
    </div>
  </div>
  {img('screenshots_records/10_admin_overview.png', 230)}
  <div class="note"><b>Key line:</b> It runs today on a laptop with open-source tools. A pilot needs no special hardware or paid services.</div>
  <div class="notes"><b>Speaker notes:</b> This is real, tested software. Mention the 107 tests and 80 browser checks, but be explicit that these prove the software works as designed, not clinical benefit. Name the risks yourself before the jury does.</div>
</section>

<!-- =============================== SLIDE 5 =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">05</span><h2>Impact, Scalability &amp; Future Scope</h2></div>
  <div class="q">What difference could your idea make?</div>
  <div class="two">
    <div>
      <h3>Expected benefits (to be measured in a pilot)</h3>
      <ul>
        <li>Faster access to a patient's history at the bedside</li>
        <li>Fewer missed abnormal readings, with clear reasons</li>
        <li>Accountable alert response and safer shift handovers</li>
        <li>Operational visibility: alerts, response times, documents, equipment</li>
      </ul>
      <h3>Target users and buyers</h3>
      <ul>
        <li><b>Users:</b> ICU nurses, doctors and administrators</li>
        <li><b>Buyers:</b> small and mid-size private hospitals, district and government hospitals, step-down units</li>
      </ul>
      <h3>Business model (hypothesis to validate)</h3>
      <ul>
        <li>Per-bed or per-facility subscription (SaaS), with a lower-cost tier for government hospitals</li>
        <li>Optional on-premise licence plus support and integration services</li>
      </ul>
    </div>
    <div>
      <h3>Path to a pilot</h3>
      <ol>
        <li>Clinicians review the thresholds and workflow.</li>
        <li>Replay anonymised historical data.</li>
        <li>Run a silent pilot in one unit, where staff don't see alerts, and compare against current practice.</li>
        <li>Measure response times and documentation completeness, with ethics approval.</li>
      </ol>
      <h3>Scalability roadmap <span class="tag t-plan">PLANNED</span></h3>
      <ul>
        <li>Multi-hospital tenancy, with data separated by hospital</li>
        <li>ABDM / ABHA health ID, lab and bedside-device integration (HL7/FHIR)</li>
        <li>Mobile notifications and multilingual OCR</li>
        <li>Experimental ML risk scoring, measured against the rule engine</li>
      </ul>
    </div>
  </div>
  {img('screenshots_records/09_response_tracker.png', 210)}
  <div class="note"><b>Our ask:</b> clinical mentors and a partner hospital for a supervised pilot.</div>
  <div class="notes"><b>Speaker notes:</b> Present the benefits as hypotheses to measure. The business model is a subscription hypothesis we still need to validate with buyers. Close with the pilot plan and the ask.</div>
</section>

<!-- =============================== REFERENCE =============================== -->
<section class="slide">
  <div class="slide-head"><span class="num">✓</span><h2>Screenshots, sources and lines to avoid</h2></div>
  <h3>Screenshots to place on slides</h3>
  <table>
    <tr><th>Slide</th><th>File (in <code>hospital_icu_management/deliverables/verification/</code>)</th><th>Shows</th></tr>
    <tr><td>2</td><td><code>screenshots_records/02_patient_record.png</code></td><td>Patient record hub</td></tr>
    <tr><td>2</td><td><code>screenshots_records/04_document_review.png</code></td><td>OCR text + human review</td></tr>
    <tr><td>2 / 3</td><td><code>screenshots_records/05_identity_mismatch.png</code></td><td>Wrong-patient warning</td></tr>
    <tr><td>3</td><td><code>screenshots_records/01_search_duplicates.png</code></td><td>Search with duplicate warnings</td></tr>
    <tr><td>3</td><td><code>screenshots_records/06_deterioration_timeline.png</code></td><td>Reading → alert → response</td></tr>
    <tr><td>4</td><td><code>screenshots_roles/06_nurse_patient_critical.png</code></td><td>Explained critical alert</td></tr>
    <tr><td>4 / 5</td><td><code>screenshots_records/10_admin_overview.png</code></td><td>Operations dashboard</td></tr>
    <tr><td>5</td><td><code>screenshots_records/09_response_tracker.png</code></td><td>Response tracker</td></tr>
  </table>
  <h3>Sources for Slide 1</h3>
  <ol>
    <li>Andersen LW, et al. The prevalence and significance of abnormal vital signs prior to in-hospital cardiac arrest. <i>Resuscitation</i>. 2016;98:112–117.</li>
    <li>Drew BJ, et al. Insights into the problem of alarm fatigue with physiologic monitor devices. <i>PLoS ONE</i>. 2014;9(10):e110274.</li>
    <li>The Joint Commission. Sentinel Event Alert, Issue 50: Medical device alarm safety in hospitals. 8 April 2013.</li>
  </ol>
  <h3>Lines to avoid on any slide</h3>
  <ul class="avoid">
    <li>“AI-powered” or “machine learning” (the engine is rule-based)</li>
    <li>“Clinically validated”, “reduces deaths” or “improves response time by X%”</li>
    <li>“Multi-hospital” or “integrated with ABDM / EHRs” as if already done (planned)</li>
    <li>“Production-ready”, “compliant” or “certified medical device”</li>
  </ul>
  <h3>Likely jury questions (short answers)</h3>
  <table>
    <tr><th style="width:34%">Question</th><th>Answer</th></tr>
    <tr><td>Is this AI?</td><td>No. It is transparent rules plus trend detection. ML is future work and would be validated on real data first.</td></tr>
    <tr><td>How do you know it works?</td><td>107 automated tests and 80 browser checks prove the software works as designed. Clinical benefit is not proven yet; that needs a supervised silent pilot.</td></tr>
    <tr><td>What if OCR is wrong?</td><td>It often is on poor scans. Values stay unverified until a clinician checks them against the original, and nothing is auto-applied to the record.</td></tr>
    <tr><td>Where does monitoring data come from?</td><td>In the demo, readings are entered or simulated. Device and EHR integration through HL7/FHIR is the next milestone.</td></tr>
    <tr><td>Privacy and security?</td><td>Login and role checks on the server, private files with no public links, upload validation, and audit of every access. It is a prototype, not yet assessed for regulatory compliance.</td></tr>
  </table>
</section>
</body></html>"""


def main():
    OUT_HTML.write_text(HTML, encoding='utf-8')
    with sync_playwright() as p:
        b = p.chromium.launch(channel='msedge')
        page = b.new_page()
        page.goto(OUT_HTML.as_uri())
        page.wait_for_load_state('networkidle')
        page.pdf(path=str(OUT_PDF), format='A4', print_background=True, display_header_footer=True,
                 header_template='<div></div>',
                 footer_template='<div style="font-size:8px;width:100%;text-align:center;color:#888">'
                                 'CarePulse · PPT content guide · page <span class="pageNumber"></span> of <span class="totalPages"></span></div>',
                 margin={'top': '14mm', 'bottom': '16mm', 'left': '14mm', 'right': '14mm'})
        page.emulate_media(media='print')
        page.set_viewport_size({'width': 794, 'height': 1123})
        page.screenshot(path=str(HERE / 'preview_full.png'), full_page=True)
        b.close()
    print(OUT_PDF, OUT_PDF.stat().st_size)


if __name__ == '__main__':
    main()
