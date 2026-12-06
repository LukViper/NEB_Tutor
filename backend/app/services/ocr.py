"""Local OCR pipeline with preprocessing and confidence honesty."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PIL import Image

from app.config import get_settings
from app.schemas.common import OCRResult

logger = logging.getLogger(__name__)


def _configure_tesseract() -> bool:
    settings = get_settings()
    try:
        import pytesseract

        if settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
        # Probe
        pytesseract.get_tesseract_version()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Tesseract unavailable: %s", exc)
        return False


def preprocess_image(image: Image.Image) -> Image.Image:
    """Grayscale + contrast-ish preprocessing via numpy/Pillow (OpenCV if available)."""
    try:
        import cv2

        arr = np.array(image.convert("RGB"))
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        gray = cv2.bilateralFilter(gray, 9, 75, 75)
        thr = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
        )
        return Image.fromarray(thr)
    except Exception:  # noqa: BLE001
        return image.convert("L")


def extract_text_from_image(path: Path) -> OCRResult:
    settings = get_settings()
    image = Image.open(path)
    processed = preprocess_image(image)

    if not _configure_tesseract():
        return OCRResult(
            extracted_text="",
            confidence=0.0,
            needs_confirmation=True,
            warning=(
                "Tesseract OCR is not installed. Install tesseract (and nepali language pack if needed), "
                "then retry — or type/correct the question manually."
            ),
        )

    import pytesseract

    try:
        data = pytesseract.image_to_data(
            processed, lang=settings.ocr_lang, output_type=pytesseract.Output.DICT
        )
        texts = []
        confs = []
        for txt, conf in zip(data.get("text", []), data.get("conf", []), strict=False):
            if not txt or not str(txt).strip():
                continue
            try:
                c = float(conf)
            except ValueError:
                c = -1
            if c >= 0:
                confs.append(c)
            texts.append(str(txt).strip())
        joined = " ".join(texts).strip()
        avg_conf = (sum(confs) / len(confs) / 100.0) if confs else 0.0
        warning = None
        if avg_conf < 0.55 or not joined:
            warning = (
                "OCR confidence is low or text is empty. Please correct the extracted text before "
                "asking the tutor. Handwriting and math OCR may be imperfect."
            )
        # Also try simple string extraction as backup
        if not joined:
            joined = pytesseract.image_to_string(processed, lang=settings.ocr_lang).strip()
        return OCRResult(
            extracted_text=joined,
            confidence=round(avg_conf, 3),
            needs_confirmation=True,
            warning=warning,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("OCR failed")
        return OCRResult(
            extracted_text="",
            confidence=0.0,
            needs_confirmation=True,
            warning=f"OCR failed: {exc}. Enter the question manually.",
        )
