"""Gemini Vision: read the text of photos (JPG/PNG) and scanned PDFs.

    read_text(data, mime_type) -> str   (raises VisionUnavailable)

Used by uniflow/files.py when a file has no text layer. The text it returns
goes through the normal pipeline (US3 classify, US4 extract, US5 summary,
US9 form check), so every grounding rule applies to it unchanged.
Without GEMINI_API_KEY scans and photos stay unreadable, as before.
"""
import logging
from l10n import N_

from . import service
from .llm import AIProviderError

log = logging.getLogger(__name__)

# Gemini accepts inline files up to ~20 MB per request (base64 adds a third).
MAX_VISION_BYTES = 14 * 1024 * 1024


class VisionUnavailable(Exception):
    """The file could not be read by Gemini Vision; the message is user-facing."""


def read_text(data, mime_type):
    llm = service.get_llm_provider()
    if llm is None or not hasattr(llm, "read_text"):
        raise VisionUnavailable(N_("Scans and photos can be read only when Gemini is configured (GEMINI_API_KEY)."))
    if len(data) > MAX_VISION_BYTES:
        raise VisionUnavailable(N_("The scan is too large to read (max 14 MB). Try a smaller photo or fewer pages."))
    try:
        return llm.read_text(data, mime_type)
    except AIProviderError as exc:
        log.warning("Gemini Vision failed: %s", exc)
        raise VisionUnavailable(N_("The scan could not be read right now. Please try again later.")) from exc
