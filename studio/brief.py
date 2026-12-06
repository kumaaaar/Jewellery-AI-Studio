"""Parse the listing brief, read the tag JSON, derive the size class from the printed weight."""
import json
import re

FIELDS = ["NAME", "CATEGORY", "AUDIENCE", "FEATURES", "BENEFIT", "SIZE", "BOX", "SCENES", "DETAIL", "QUOTE"]
SMALL_BELOW_G, MEDIUM_MAX_G = 3.0, 8.0   # the store's own table, change to suit


def parse_brief(text: str) -> dict:
    """'NAME: x' lines -> dict. Missing fields come back as ''. Lines without a known label
    are appended to the field above (models sometimes wrap lines)."""
    out = {f: "" for f in FIELDS}
    cur = None
    for line in text.replace("**", "").splitlines():
        m = re.match(r"\s*([A-Z]+)\s*:\s*(.*)", line)
        if m and m.group(1) in out:
            cur = m.group(1)
            out[cur] = m.group(2).strip()
        elif cur and line.strip():
            out[cur] += " " + line.strip()
    return out


def missing_fields(brief: dict) -> list[str]:
    return [f for f in FIELDS if not brief.get(f, "").strip()]


def parse_json_object(text: str) -> dict:
    """First {...} object in a model reply (small local models add chatter around it)."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
        return d if isinstance(d, dict) else {}
    except json.JSONDecodeError:
        return {}


def to_float(v):
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def size_class(gross_g, net_g=None):
    """Small / Medium / Large from the gross weight (net if no gross); None without a weight."""
    w = to_float(gross_g) or to_float(net_g)
    if w is None:
        return None
    return "small" if w < SMALL_BELOW_G else "medium" if w <= MEDIUM_MAX_G else "large"


def category_key(text: str) -> str:
    t = (text or "").lower()
    for k in ("pendant", "earring", "ring", "necklace", "bracelet", "bangle", "waistbelt"):
        if k in t:
            return "bracelet" if k == "bangle" else k
    return "other"
