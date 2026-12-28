"""Upload validation: size, extension AND actual file content (magic bytes) must agree.

Only four kinds of file are accepted. Anything else - executables, HTML/SVG/script files,
Office documents, archives, or a file whose content does not match its extension - is rejected.
"""
import hashlib
import os

from django.conf import settings

ALLOWED = {
    # extension: content type
    '.pdf': 'application/pdf',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.txt': 'text/plain',
}


class UploadRejected(Exception):
    pass


def _sniff(head: bytes):
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    return None


def _looks_like_plain_text(data: bytes):
    if b'\x00' in data:
        return False
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        return False
    lowered = text[:4096].lower()
    # refuse markup/script that a browser could render or execute
    return not any(tag in lowered for tag in ('<script', '<html', '<svg', '<!doctype', '<?php', '<iframe'))


def validate_upload(uploaded):
    """Return (content_type, sha256, size) or raise UploadRejected with a user-facing message."""
    max_bytes = settings.CAREPULSE_MAX_UPLOAD_MB * 1024 * 1024
    name = os.path.basename(uploaded.name or '')
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED:
        raise UploadRejected('Unsupported file type. Upload a PDF, PNG, JPEG or plain-text (.txt) file.')
    if uploaded.size == 0:
        raise UploadRejected('The file is empty.')
    if uploaded.size > max_bytes:
        raise UploadRejected(f'The file is larger than {settings.CAREPULSE_MAX_UPLOAD_MB} MB.')
    digest = hashlib.sha256()
    head = b''
    for chunk in uploaded.chunks():
        if not head:
            head = chunk[:16]
        digest.update(chunk)
    uploaded.seek(0)
    expected = ALLOWED[ext]
    if expected == 'text/plain':
        data = uploaded.read()
        uploaded.seek(0)
        if _sniff(data[:16]) or not _looks_like_plain_text(data):
            raise UploadRejected('The .txt file is not plain UTF-8 text (or contains markup/script).')
    elif _sniff(head) != expected:
        raise UploadRejected('The file content does not match its extension - upload rejected.')
    return expected, digest.hexdigest(), uploaded.size
