"""The workflow: photo -> tag + brief -> (owner confirms) -> six prompts -> tiles."""
import io
import json
import shutil
import time
from pathlib import Path

from PIL import Image

from . import brief as B
from . import db, ocr, writer
from .config import DATA_DIR

REF_DIR = DATA_DIR / "references"
BOX_FOR = {"earring": "small", "necklace": "long", "pendant": "pendant"}   # which box photo per category
BRIEF_USER = "Write the listing brief for the attached product photo."


def analyse(vision, photo: bytes, user: str, filename: str = "upload.png", db_path=None) -> str:
    """Reads the tag and writes the brief. Creates the product (status 'brief') and returns its SKU.
    Nothing is generated yet: the employee must check the brief first."""
    tag = B.parse_json_object(vision.complete(writer.load_prompt("extract_tag.txt"), "Read this photo.", [photo]))
    brief = B.parse_brief(vision.complete(writer.load_prompt("listing_brief.txt"), BRIEF_USER, [photo]))
    printed = ocr.read_text(photo)           # free OCR (if installed): printed numbers beat model guesses
    if printed:
        found = ocr.parse_weights(printed)
        tag.update(found)
        tag["ocr_used"] = True
        if not tag.get("printed_text"):
            tag["printed_text"] = " | ".join(printed.splitlines())[:400]
    category = B.category_key(tag.get("category") or brief.get("CATEGORY"))
    for k in ("gross_weight_g", "net_weight_g", "stone_weight_g"):
        tag[k] = B.to_float(tag.get(k))
    cls = B.size_class(tag.get("gross_weight_g"), tag.get("net_weight_g"))
    up = DATA_DIR / "uploads"
    up.mkdir(parents=True, exist_ok=True)
    raw = up / f"{int(time.time() * 1000)}-{Path(filename).name}"
    raw.write_bytes(photo)
    sku = db.add_product(category, brief, tag, cls, raw, user, db_path)
    return sku


def write_six_prompts(vision, sku: str, db_path=None) -> list[str]:
    p = db.get_product(sku, db_path)
    prompts = writer.write_prompts(vision, json.loads(p["brief"]), p["width_mm"], p["height_mm"])
    db.update_product(sku, db_path, prompts=prompts, status="prompts")
    return prompts


def reference_for(slot: str, category: str, cls: str | None) -> tuple[Path | None, str]:
    """The store-supplied photo a tile needs, or (None, why it can't be made)."""
    if slot == "box":
        kind = BOX_FOR.get(category) or ("pendant" if "pendant" in category else None)
        p = REF_DIR / "boxes" / f"{kind}.jpg" if kind else None
        return (p, "") if p and p.exists() else (None, f"no {kind or category} box photo uploaded")
    if slot in ("home", "onthego"):
        if not cls:
            return None, "no weight on the photo, so no size class"
        p = REF_DIR / category / f"{cls}.jpg"
        return (p, "") if p.exists() else (None, f"no {cls} model photo for {category}")
    return None, ""


def _to_tile(data: bytes) -> bytes:
    img = Image.open(io.BytesIO(data)).convert("RGB").resize((1024, 1024))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def make_tile(image_provider, sku: str, slot: str, db_path=None) -> str:
    """Makes (or skips) one tile; returns 'ok' or 'skipped'."""
    p = db.get_product(sku, db_path)
    prompts = json.loads(p["prompts"] or "[]")
    if len(prompts) != 6:
        raise ValueError("Write the six prompts first.")
    folder = DATA_DIR / "products" / sku
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{sku}-{writer.SLOTS.index(slot) + 1:02d}-{slot}.jpg"
    raw = Path(p["raw_path"]).read_bytes()
    ref, why = reference_for(slot, p["category"], p["size_class"])
    if slot == "size" and not (p["width_mm"] and p["height_mm"]):
        db.set_tile(sku, slot, "", "skipped", "width and height (mm) not confirmed", db_path)
        return "skipped"
    if slot in ("box", "home", "onthego") and ref is None:
        db.set_tile(sku, slot, "", "skipped", why, db_path)
        return "skipped"
    if slot == "box":
        out.write_bytes(_to_tile(ref.read_bytes()))   # the store's own box photo, as it is
    else:
        refs = [raw] + ([ref.read_bytes()] if ref else [])
        out.write_bytes(_to_tile(image_provider.generate(prompts[writer.SLOTS.index(slot)], refs)))
    db.set_tile(sku, slot, str(out), "ok", "", db_path)
    return "ok"


def make_all_tiles(image_provider, sku: str, db_path=None) -> dict:
    res = {s: make_tile(image_provider, sku, s, db_path) for s in writer.SLOTS}
    db.update_product(sku, db_path, status="images")
    return res


def can_delete(product: dict, user: str, role: str) -> bool:
    """An admin can delete anything; an employee only what they created."""
    return role == "admin" or product.get("created_by") == user


def delete_tile(sku: str, slot: str, user: str, role: str, db_path=None) -> None:
    p = db.get_product(sku, db_path)
    if not p or not can_delete(p, user, role):
        raise PermissionError("You can only delete your own products.")
    t = db.get_tiles(sku, db_path).get(slot)
    if t and t["path"]:
        Path(t["path"]).unlink(missing_ok=True)
    db.delete_tile_row(sku, slot, db_path)


def delete_product(sku: str, user: str, role: str, db_path=None) -> None:
    """Removes the details, the images and the uploaded photo. Cannot be undone."""
    p = db.get_product(sku, db_path)
    if not p or not can_delete(p, user, role):
        raise PermissionError("You can only delete your own products.")
    shutil.rmtree(DATA_DIR / "products" / sku, ignore_errors=True)
    if p.get("raw_path"):
        Path(p["raw_path"]).unlink(missing_ok=True)
    db.delete_product_rows(sku, db_path)


def delete_reference(kind: str, name: str, *parts: str) -> None:
    """kind 'model' -> references/<category>/<size>.jpg ; 'box' -> references/boxes/<kind>.jpg"""
    f = (REF_DIR / parts[0] / f"{name}.jpg") if kind == "model" else (REF_DIR / "boxes" / f"{name}.jpg")
    f.unlink(missing_ok=True)
