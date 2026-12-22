"""Source detection and OCR (spec 6.1 steps 2–3).

Per page: a PDF page with a usable text layer is read with PyMuPDF (no OCR); otherwise the
page is rendered, cleaned (upscale small images, deskew, light blur) and read with Tesseract
(``vie``). Images go straight to OCR. PaddleOCR is not used (ADR-0009).
"""

import io
from dataclasses import dataclass, field

import numpy as np

MIN_TEXT_CHARS = 40
OCR_DPI = 300
VISION_DPI = 150  # page images for a vision model
MAX_IMAGES = 3
SKEW_WIDTH = 1000  # px; the angle search runs on a small copy
MAX_SKEW = 5.0  # degrees
BLUR_SIGMA = 1.2


@dataclass
class ExtractedText:
    text: str
    source_type: str  # text_layer | ocr | mixed
    pages: list[str] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)  # scanned pages, for vision models


def _rotate(gray: "np.ndarray", angle: float) -> "np.ndarray":
    import cv2

    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(
        gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )


def skew_angle(gray: "np.ndarray") -> float:
    """Angle (degrees) that makes text rows horizontal, by projection profile.

    Text rows aligned with pixel rows give sharp steps between ink and gaps, so the best angle
    maximises the squared difference of neighbouring row sums. Unlike a bounding rectangle this
    is not thrown off by speckle noise or by a page whose lines have very different lengths.
    """
    import cv2

    scale = SKEW_WIDTH / gray.shape[1]
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ink = cv2.threshold(small, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    ink = ink.astype(np.float32)

    def sharpness(angle: float) -> float:
        rows = _rotate(ink, angle).sum(axis=1)
        return float(np.square(np.diff(rows)).sum())

    coarse = max(np.arange(-MAX_SKEW, MAX_SKEW + 0.01, 1.0), key=sharpness)
    return float(max(np.arange(coarse - 0.8, coarse + 0.81, 0.2), key=sharpness))


def preprocess(image: "np.ndarray") -> "np.ndarray":
    """Grey, upscale small images, deskew, then a light blur against speckle (ADR-0013)."""
    import cv2

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    height = gray.shape[0]
    if height < 1600:  # low DPI scans: upscale so glyphs are ~30 px high
        factor = 1600 / height
        gray = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    angle = skew_angle(gray)
    if abs(angle) > 0.15:
        gray = _rotate(gray, angle)
    return cv2.GaussianBlur(gray, (0, 0), BLUR_SIGMA)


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
        return ExtractedText(text, "ocr", [text], [data])
    import pymupdf

    pages: list[str] = []
    kinds: set[str] = set()
    images: list[bytes] = []
    with pymupdf.open(stream=io.BytesIO(data), filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
        for page in pdf:
            layer = page.get_text().replace("\xa0", " ").strip()
            if len(layer) >= MIN_TEXT_CHARS:
                pages.append(layer)
                kinds.add("text_layer")
                continue
            pixmap = page.get_pixmap(dpi=OCR_DPI)
            pages.append(ocr_image(_decode(pixmap.tobytes("png"))))
            if len(images) < MAX_IMAGES:
                images.append(page.get_pixmap(dpi=VISION_DPI).tobytes("png"))
            kinds.add("ocr")
    source = kinds.pop() if len(kinds) == 1 else "mixed"
    return ExtractedText("\n\n".join(pages), source, pages, images)
