import json
from pathlib import Path

from openpyxl import Workbook

from . import db

COLS = ["SKU", "Category", "Name", "Gross wt (g)", "Net wt (g)", "Purity", "Supplier", "Weights verified",
        "Size class", "Width (mm)", "Height (mm)", "Features", "Benefit", "In the box", "Tagline", "Status"]


def build_catalogue(out_path, db_path=None) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Catalogue"
    ws.append(COLS)
    for p in db.list_products(db_path):
        b, t = json.loads(p["brief"] or "{}"), json.loads(p["tag"] or "{}")
        ws.append([p["sku"], p["category"], b.get("NAME"), t.get("gross_weight_g"), t.get("net_weight_g"),
                   t.get("purity"), t.get("supplier"), "yes" if p["weights_verified"] else "NO - check the tag",
                   p["size_class"], p["width_mm"], p["height_mm"], b.get("FEATURES"), b.get("BENEFIT"),
                   b.get("BOX"), b.get("QUOTE"), p["status"]])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 22
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
