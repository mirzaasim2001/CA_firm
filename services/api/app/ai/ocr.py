"""OCR for scanned statements.

Plenty of Indian bank statements arrive as a scan or a phone photo, with no text
layer at all. This module rasterises those pages and runs Tesseract over them.

Pipeline order matters: we always try the embedded text layer first, because it
is exact and free. OCR is the fallback, and it is lossy - a misread digit in an
amount is a real risk. Anything that comes through OCR is marked as such so the
balance check and the UI can treat it with more suspicion.
"""

from __future__ import annotations

import io
import logging
import re

from ..config import settings

log = logging.getLogger(__name__)

# A page with a text layer typically yields hundreds of characters. Below this,
# assume the "text" is stray artefacts and treat the page as scanned.
MIN_CHARS_PER_PAGE = 60

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")


class OcrUnavailable(RuntimeError):
    pass


def available() -> tuple[bool, str | None]:
    """Is the OCR toolchain actually installed in this image?"""
    if not settings.ocr_enabled:
        return False, "OCR_ENABLED is false"
    try:
        import pytesseract  # noqa: F401
        import pypdfium2  # noqa: F401
    except ImportError as exc:
        return False, f"missing python package: {exc.name}"
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
    except Exception as exc:
        return False, f"tesseract binary not usable: {exc}"
    return True, None


def looks_scanned(extracted: str, page_count: int) -> bool:
    """Decide whether the text layer is real or the document is a scan."""
    if page_count <= 0:
        return False
    meaningful = re.sub(r"[\s|\-_]+", "", extracted)
    return len(meaningful) < MIN_CHARS_PER_PAGE * page_count


def ocr_pdf(content: bytes) -> str:
    """Rasterise every page and OCR it."""
    ok, reason = available()
    if not ok:
        raise OcrUnavailable(reason or "OCR unavailable")

    import pypdfium2 as pdfium
    import pytesseract

    doc = pdfium.PdfDocument(content)
    try:
        pages = min(len(doc), settings.ocr_max_pages)
        if len(doc) > settings.ocr_max_pages:
            log.warning(
                "OCR truncated to %s of %s pages", settings.ocr_max_pages, len(doc)
            )

        out: list[str] = []
        for i in range(pages):
            # pypdfium2 renders at 72 dpi * scale.
            bitmap = doc[i].render(scale=settings.ocr_dpi / 72)
            image = bitmap.to_pil()
            text = pytesseract.image_to_string(
                _prepare(image), lang=settings.ocr_language, config="--psm 6"
            )
            out.append(f"\n--- page {i + 1} (OCR) ---\n{text}")
        return "\n".join(out)
    finally:
        doc.close()


def ocr_image(content: bytes) -> str:
    ok, reason = available()
    if not ok:
        raise OcrUnavailable(reason or "OCR unavailable")

    import pytesseract
    from PIL import Image

    image = Image.open(io.BytesIO(content))
    return pytesseract.image_to_string(
        _prepare(image), lang=settings.ocr_language, config="--psm 6"
    )


def _prepare(image):
    """Greyscale and upscale small images.

    Tesseract wants roughly 300 dpi. Phone photos of a statement are often well
    below that, and upscaling measurably improves digit recognition - which is
    the part that matters most here.
    """
    from PIL import Image

    if image.mode != "L":
        image = image.convert("L")
    if image.width < 1600:
        ratio = 1600 / image.width
        image = image.resize(
            (1600, int(image.height * ratio)), Image.LANCZOS
        )
    return image
