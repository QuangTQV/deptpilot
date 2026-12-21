"""Source detection and OCR (spec 6.1 steps 2–3).

Per page: a PDF page with a usable text layer is read with PyMuPDF (no OCR); otherwise the
page is rendered, cleaned (deskew, denoise, upscale small images) and read with Tesseract
(``vie``). Images go straight to OCR. PaddleOCR is not used (ADR-0009).
"""

import io
from dataclasses import dataclass, field

import numpy as np

MIN_TEXT_CHARS = 40
OCR_DPI = 300


@dataclass
class ExtractedText:
    text: str
    source_type: str  # text_layer | ocr | mixed
    pages: list[str] = field(default_factory=list)


def preprocess(image: "np.ndarray") -> "np.ndarray":
    import cv2

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    height = gray.shape[0]
    if height < 1600:  # low DPI scans: upscale so glyphs are ~30 px high
        factor = 1600 / height
        gray = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    gray = cv2.fastNlMeansDenoising(gray, h=12)
    binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coords = np.column_stack(np.where(binary > 0))
    if len(coords) > 100:
        angle = cv2.minAreaRect(coords.astype(np.float32))[-1]
        angle = angle - 90 if angle > 45 else angle
        if 0.3 < abs(angle) < 10:
            h, w = gray.shape
            matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
            gray = cv2.warpAffine(
                gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
            )
    return gray


def ocr_image(image: "np.ndarray") -> str:
    import pytesseract  # type: ignore[import-untyped]

    text: str = pytesseract.image_to_string(preprocess(image), lang="vie", config="--psm 6")
    return text


def _decode(data: bytes) -> "np.ndarray":
    import cv2

    array = np.frombuffer(data, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("unreadable image")
    return image


def extract_text(name: str, data: bytes) -> ExtractedText:
    lower = name.lower()
    if lower.endswith((".png", ".jpg", ".jpeg")):
        text = ocr_image(_decode(data))
        return ExtractedText(text, "ocr", [text])
    import pymupdf

    pages: list[str] = []
    kinds: set[str] = set()
    with pymupdf.open(stream=io.BytesIO(data), filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
        for page in pdf:
            layer = page.get_text().replace("\xa0", " ").strip()
            if len(layer) >= MIN_TEXT_CHARS:
                pages.append(layer)
                kinds.add("text_layer")
                continue
            pixmap = page.get_pixmap(dpi=OCR_DPI)
            pages.append(ocr_image(_decode(pixmap.tobytes("png"))))
            kinds.add("ocr")
    source = kinds.pop() if len(kinds) == 1 else "mixed"
    return ExtractedText("\n\n".join(pages), source, pages)
