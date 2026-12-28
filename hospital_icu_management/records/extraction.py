"""Text extraction for uploaded documents.

* .txt  -> read directly.
* .pdf / .png / .jpg -> local OCR with the engine built into Windows 10/11 (Windows.Media.Ocr,
  scanned PDFs rendered page-by-page with Windows.Data.Pdf) via records/ocr/windows_ocr.ps1.
  No third-party OCR package and no network access is used.
* When OCR is unavailable (non-Windows host, disabled, no language pack) or fails, the document is
  still stored and the user enters/classifies the information manually.

The application never depends on OCR to run.
"""
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

SCRIPT = Path(__file__).resolve().parent / 'ocr' / 'windows_ocr.ps1'
MAX_PAGES = 5
TIMEOUT_SECONDS = 90


@dataclass
class ExtractionResult:
    status: str  # values of MedicalDocument.EXTRACTION_CHOICES
    text: str = ''
    engine: str = ''
    error: str = ''
    pages: int = 0
    quality: dict = field(default_factory=dict)


def ocr_available():
    return (getattr(settings, 'CAREPULSE_OCR_ENABLED', False) and sys.platform.startswith('win')
            and SCRIPT.exists() and shutil.which('powershell') is not None)


def text_quality(text):
    """Cheap readability heuristic: share of letters/digits among non-space characters."""
    compact = ''.join(text.split())
    if not compact:
        return {'chars': 0, 'alnum_ratio': 0.0}
    alnum = sum(c.isalnum() for c in compact)
    return {'chars': len(compact), 'alnum_ratio': round(alnum / len(compact), 2)}


def run_windows_ocr(path):
    """Run the PowerShell OCR script; returns the parsed JSON dict."""
    proc = subprocess.run(
        ['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(SCRIPT),
         '-Path', str(path), '-MaxPages', str(MAX_PAGES)],
        capture_output=True, timeout=TIMEOUT_SECONDS,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    out = proc.stdout.decode('utf-8', errors='replace').strip().splitlines()
    if not out:
        return {'ok': False, 'error': 'OCR produced no output'}
    return json.loads(out[-1])


def extract_text(path, content_type):
    if content_type == 'text/plain':
        with open(path, 'rb') as fh:
            text = fh.read().decode('utf-8', errors='replace')
        return ExtractionResult(status='text' if text.strip() else 'no_text', text=text, engine='direct',
                                pages=1, quality=text_quality(text))
    if not ocr_available():
        return ExtractionResult(status='unavailable', engine='',
                                error='Local OCR is not available on this server - enter details manually.')
    try:
        data = run_windows_ocr(os.path.abspath(path))
    except subprocess.TimeoutExpired:
        return ExtractionResult(status='failed', engine='windows.media.ocr', error='OCR timed out.')
    except (OSError, ValueError) as exc:
        return ExtractionResult(status='failed', engine='windows.media.ocr', error=f'OCR error: {exc}'[:250])
    if not data.get('ok'):
        return ExtractionResult(status='failed', engine='windows.media.ocr', error=str(data.get('error', ''))[:250])
    pages = data.get('pages') or []
    text = '\n\n'.join(f"--- page {p.get('page')} ---\n{p.get('text', '')}" if len(pages) > 1 else p.get('text', '')
                       for p in pages)
    q = text_quality(text)
    if q['chars'] == 0:
        status = 'no_text'
    elif q['chars'] < 40 or q['alnum_ratio'] < 0.6:
        status = 'ocr_low_quality'
    else:
        status = 'ocr'
    if data.get('page_count', 0) > MAX_PAGES:
        q['note'] = f"Only the first {MAX_PAGES} of {data['page_count']} pages were read."
    return ExtractionResult(status=status, text=text, engine=f"windows.media.ocr ({data.get('language', '')})",
                            pages=len(pages), quality=q)
