"""Generate SYNTHETIC demonstration medical documents (fictional patients and facilities).

    ..\\tools_venv\\Scripts\\python.exe tools\\make_demo_documents.py

Writes to hospital_icu_management/records/demo_documents/:
  rohan_lab_report_scan.png                 scanned-style lab report image
  rohan_previous_discharge_summary_scan.pdf image-only PDF (no text layer) - needs OCR
  meera_prescription.txt                    plain-text prescription
  kavya_lab_report_for_live_upload.png      for the live upload demonstration
Every document is stamped "SYNTHETIC DEMONSTRATION DOCUMENT".
"""
import base64
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / 'hospital_icu_management' / 'records' / 'demo_documents'
STYLE = """<style>body{font-family:Arial,Helvetica,sans-serif;padding:36px 44px;width:820px;color:#111;background:#fbfaf6}
h2{margin:0 0 4px} .stamp{color:#a00;font-weight:bold;border:2px solid #a00;display:inline-block;padding:2px 8px;margin:6px 0 14px}
table{border-collapse:collapse} td,th{border:1px solid #444;padding:6px 10px;font-size:15px} p{font-size:15px;margin:6px 0}</style>"""

LAB_ROHAN = STYLE + """<h2>CITY GENERAL HOSPITAL (FICTIONAL) - LABORATORY REPORT</h2><div class="stamp">SYNTHETIC DEMONSTRATION DOCUMENT</div>
<p>Patient: Rohan Demo &nbsp;&nbsp; Patient ID: DEMO-ICU-002 &nbsp;&nbsp; Sex: M &nbsp;&nbsp; Age: 67</p>
<p>Sample collected: 12/10/2026 &nbsp;&nbsp; Specimen: Venous blood</p>
<p>Hemoglobin 11.2 g/dL (ref 13.0-17.0)</p>
<p>WBC Count 13.8 x10^9/L (ref 4.0-11.0)</p>
<p>Platelets 210 x10^9/L (ref 150-400)</p>
<p>Creatinine 1.4 mg/dL (ref 0.7-1.3)</p>
<p>CRP 64 mg/L (ref &lt;5)</p>
<p>Reported by: Dr. A. Sample, Pathology (fictional)</p>"""

LAB_KAVYA = STYLE + """<h2>DISTRICT DIAGNOSTICS (FICTIONAL) - LAB REPORT</h2><div class="stamp">SYNTHETIC DEMONSTRATION DOCUMENT</div>
<p>Patient: Kavya Demo &nbsp;&nbsp; Patient ID: DEMO-ICU-003 &nbsp;&nbsp; Sex: F</p>
<p>Date: 13/10/2026 &nbsp;&nbsp; Specimen: Arterial / venous blood</p>
<p>Hemoglobin 12.6 g/dL (ref 12.0-15.0)</p>
<p>Lactate 2.9 mmol/L (ref 0.5-2.0)</p>
<p>Sodium 133 mmol/L (ref 135-145)</p>
<p>Potassium 3.4 mmol/L (ref 3.5-5.1)</p>
<p>Glucose 162 mg/dL (fasting ref 70-100)</p>
<p>Verified by: Lab technologist (fictional)</p>"""

DISCHARGE_ROHAN = STYLE + """<h2>RURAL DISTRICT HOSPITAL (FICTIONAL)</h2><h3 style="margin:0">DISCHARGE SUMMARY</h3><div class="stamp">SYNTHETIC DEMONSTRATION DOCUMENT</div>
<p>Patient: Rohan Demo &nbsp;&nbsp; UHID: DEMO-ICU-002 &nbsp;&nbsp; Age/Sex: 66 / M</p>
<p>Date of admission: 24/02/2026 &nbsp;&nbsp; Date of discharge: 02/03/2026</p>
<p>Diagnosis: Community-acquired pneumonia, right lower lobe</p>
<p>Allergies: Penicillin (skin rash)</p>
<p>Course in hospital: Treated with IV antibiotics and oxygen; improved and discharged stable.</p>
<p>Discharge medications:</p>
<p>Tab. Azithromycin 500 mg once daily x 3 days</p>
<p>Tab. Paracetamol 650 mg SOS for fever</p>
<p>Follow-up: Chest physician after 2 weeks.</p>
<p>Signed: Medical Officer (fictional)</p>"""

PRESCRIPTION_MEERA = """CITY HEART CLINIC (FICTIONAL) - OUTPATIENT PRESCRIPTION
SYNTHETIC DEMONSTRATION DOCUMENT

Patient: Meera Demo    Patient ID: DEMO-ICU-001    Date: 05/09/2026

Diagnosis: Essential hypertension; Type 2 diabetes mellitus
Allergies: No known drug allergies documented by prescriber

Rx
1. Tab. Amlodipine 5 mg once daily
2. Tab. Metformin 500 mg twice daily after meals
3. Tab. Atorvastatin 10 mg at night

Review after 3 months.
Dr. B. Example, MD (fictional)
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'meera_prescription.txt').write_text(PRESCRIPTION_MEERA, encoding='utf-8')
    with sync_playwright() as p:
        b = p.chromium.launch(channel='msedge')
        pg = b.new_page(viewport={'width': 910, 'height': 700})
        for name, html in (('rohan_lab_report_scan.png', LAB_ROHAN), ('kavya_lab_report_for_live_upload.png', LAB_KAVYA)):
            pg.set_content(html)
            pg.screenshot(path=str(OUT / name), full_page=True)
        pg.set_content(DISCHARGE_ROHAN)
        png = pg.screenshot(full_page=True)
        img = base64.b64encode(png).decode()
        # image-only PDF: no text layer, exactly like a scanned page
        pg.set_content(f'<html><body style="margin:0"><img src="data:image/png;base64,{img}" style="width:100%"></body></html>')
        pg.pdf(path=str(OUT / 'rohan_previous_discharge_summary_scan.pdf'), format='A4')
        b.close()
    for f in sorted(OUT.iterdir()):
        print(f.name, f.stat().st_size)


if __name__ == '__main__':
    main()
