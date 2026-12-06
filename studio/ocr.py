"""Free text reading for the tag, without any AI model. RapidOCR is optional (pip install -r
requirements-ocr.txt). A printed number read by OCR beats a number a small vision model guessed."""
import io
import re

from .config import env

_engine = None


def _import_engine():
    """Newer 'rapidocr' package first (works on current Python), then the older 'rapidocr_onnxruntime'
    (only Python below 3.13). Returns (kind, class) or None."""
    try:
        from rapidocr import RapidOCR
        import onnxruntime  # noqa: F401
        return "new", RapidOCR
    except ImportError:
        pass
    try:
        from rapidocr_onnxruntime import RapidOCR
        return "old", RapidOCR
    except ImportError:
        return None


def available() -> bool:
    if env("OCR_ENGINE", "auto").lower() == "off":
        return False
    return _import_engine() is not None


def read_text(photo: bytes) -> str:
    """All text found on the photo, one line per text box ('' if OCR isn't installed or fails)."""
    global _engine
    if env("OCR_ENGINE", "auto").lower() == "off":
        return ""
    found = _import_engine()
    if not found:
        return ""
    kind, cls = found
    try:
        import numpy as np
        from PIL import Image
        _engine = _engine or cls()
        arr = np.array(Image.open(io.BytesIO(photo)).convert("RGB"))
        res = _engine(arr)
        if kind == "new":                       # result object with .txts
            return "\n".join(getattr(res, "txts", None) or [])
        result = res[0] if isinstance(res, tuple) else res   # old: ([[box, text, score], ...], timings)
        return "\n".join(r[1] for r in (result or []))
    except Exception:
        return ""


NUM = r"(\d{1,4}(?:[.,]\d{1,3})?)"
LABEL = {
    "gross_weight_g": r"(?:GROSS|GRS|GR|G)\.?[ \t]*(?:WT|WEIGHT)\.?",
    "net_weight_g": r"NET\.?[ \t]*(?:WT|WEIGHT)\.?",
    "stone_weight_g": r"(?:STONE|STN|ST)\.?[ \t]*(?:WT|WEIGHT)\.?",
}
UNIT = r"(?:G|GM|GMS|GRM|GRMS|GRAMS?)?\.?"


def _num(s: str):
    try:
        v = float(s.replace(",", "."))
        return v if 0 < v < 5000 else None
    except ValueError:
        return None


def parse_weights(text: str) -> dict:
    """Weights and purity from tag text. Only labelled numbers count: a bare '3.05' is ignored."""
    t = (text or "").upper().replace("O.", "0.")
    out = {}
    for key, lab in LABEL.items():
        m = re.search(lab + r"[ \t]*[:=\-]?[ \t]*" + NUM, t) or \
            re.search(NUM + r"[ \t]*" + UNIT + r"[ \t]*" + lab, t)
        if m:
            v = _num(m.group(1))
            if v:
                out[key] = v
    m = re.search(r"\b(14|18|20|21|22|24)[ \t]*K(?:T|ARAT)?\b", t)
    if m:
        out["purity"] = f"{m.group(1)}K"
    else:
        m = re.search(r"\b(916|750|585|999|995)\b[ \t]*(?:HALLMARK|HM|BIS|HUID|FINE|PURITY)", t) or \
            re.search(r"(?:HALLMARK|HM|BIS|HUID|PURITY)[ \t]*[:\-]?[ \t]*\b(916|750|585|999|995)\b", t)
        if m:
            out["purity"] = m.group(1)
    return out
