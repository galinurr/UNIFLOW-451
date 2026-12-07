"""File validation and text extraction. Works on bytes in memory only:
nothing is written to the local disk.

PDF and DOCX are read directly. Photos (JPG/PNG) and scanned PDFs without a
text layer are read by Gemini Vision (ai/vision.py)."""
import hashlib
from l10n import N_
import io
import zipfile

ALLOWED_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
# Photos and scans (read by Gemini Vision): accepted for documents (US2) and
# request attachments (US8).
IMAGE_TYPES = {"jpg": "image/jpeg", "png": "image/png"}
ATTACHMENT_TYPES = dict(ALLOWED_TYPES, **IMAGE_TYPES)
DOCUMENT_TYPES = ATTACHMENT_TYPES
TEXT_SOURCE_FILE = "file"      # text layer of a PDF / DOCX
TEXT_SOURCE_VISION = "vision"  # read from a photo or scan by Gemini Vision
EXT_ALIASES = {"jpeg": "jpg"}
MIN_TEXT_CHARS = 20  # less than this is treated as "no readable text"


class UnreadableDocument(Exception):
    pass


def file_extension(filename):
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].lower()


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def has_valid_signature(data, ext):
    """Check the file *content*, not just its name (US2).
    PDF: '%PDF-' magic within the first 1 KB (allowed by the PDF spec).
    DOCX: a ZIP archive that really contains word/document.xml."""
    if ext == "pdf":
        return b"%PDF-" in data[:1024]
    if ext == "docx":
        if not data.startswith(b"PK\x03\x04"):
            return False
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                return "word/document.xml" in zf.namelist()
        except zipfile.BadZipFile:
            return False
    return False


def has_valid_attachment_signature(data, ext):
    """Like has_valid_signature, plus JPEG and PNG magic bytes."""
    if ext == "jpg":
        return data.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    return has_valid_signature(data, ext)


def _direct_text(data, ext):
    """Text layer of a PDF / DOCX ("" when there is none)."""
    try:
        if ext == "pdf":
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                pages = [page.extract_text() or "" for page in pdf.pages]
            return "\n\n".join(pages).strip()
        if ext == "docx":
            import docx
            document = docx.Document(io.BytesIO(data))
            parts = [p.text for p in document.paragraphs]
            for table in document.tables:  # university forms often live in tables
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if len(cells) == 2 and cells[0] and cells[1]:
                        parts.append(f"{cells[0]}: {cells[1]}")
                    else:
                        parts.append(" ".join(c for c in cells if c))
            return "\n".join(parts).strip()
    except Exception as exc:
        raise UnreadableDocument(N_("The file could not be read — it may be damaged or password-protected.")) from exc
    raise UnreadableDocument(N_("Unsupported file type."))


def read_document(data, ext):
    """Return (text, source); source is "file" or "vision".
    Raise UnreadableDocument with a user-facing message."""
    if ext in IMAGE_TYPES or ext == "pdf" or ext == "docx":
        text = "" if ext in IMAGE_TYPES else _direct_text(data, ext)
        if len(text) >= MIN_TEXT_CHARS:
            return text, TEXT_SOURCE_FILE
        if ext == "docx":
            raise UnreadableDocument(N_("No readable text found — the document is empty."))
        # a photo, or a PDF that is only scanned pages: Gemini Vision
        from ai.vision import VisionUnavailable, read_text
        try:
            text = read_text(data, ATTACHMENT_TYPES[ext]).strip()
        except VisionUnavailable as exc:
            # kept in English with the document; shown with i18n_text.document_error
            raise UnreadableDocument(f"No text layer — the document is a scan or a photo. {exc}") from exc
        if len(text) < MIN_TEXT_CHARS:
            raise UnreadableDocument(N_("No readable text found on the scan or photo."))
        return text, TEXT_SOURCE_VISION
    raise UnreadableDocument(N_("Unsupported file type."))


def extract_text(data, ext):
    """Return the document text, or raise UnreadableDocument."""
    return read_document(data, ext)[0]
