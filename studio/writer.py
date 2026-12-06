"""Turns a confirmed brief into exactly six image prompts using the FIXED instruction file."""
from . import brief as B
from .config import PROMPT_DIR

SOURCE_SENTENCE = ("The attached reference photo is the single source of truth for the product: keep the "
                   "product exactly as it appears there, including its colors, materials, printed text, shape, "
                   "and proportions, never replace it with a different product, and if anything in this prompt "
                   "conflicts with the reference photo, follow the reference photo.")
TAIL = "photorealistic; 1024 by 1024 pixel square composition; sRGB color; no watermark"
SLOTS = ["main", "features", "home", "size", "box", "onthego"]
SLOT_NAMES = {"main": "Main image", "features": "Feature infographic", "home": "Lifestyle: home",
              "size": "Size and scale", "box": "What's in the box", "onthego": "Lifestyle: on the go"}


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8").strip()


def split_six(text: str) -> list[str]:
    parts = [p.strip() for p in text.split("*") if p.strip()]
    return parts


def enforce(prompt: str) -> str:
    """Every prompt must carry the source-of-truth sentence and end with the fixed tail."""
    p = prompt.strip()
    if SOURCE_SENTENCE not in p:
        p = f"{p} {SOURCE_SENTENCE}"
    if p.endswith(TAIL):
        return p
    return f"{p.rstrip('. ')}. {TAIL}"


def measurements_line(width_mm=None, height_mm=None) -> str:
    w, h = B.to_float(width_mm), B.to_float(height_mm)
    return f"width {w:g} mm, height {h:g} mm" if w and h else "not measured"


def write_prompts(vision, brief: dict, width_mm=None, height_mm=None) -> list[str]:
    system = load_prompt("image_prompt_writer.txt")
    user = "\n".join(f"{f}: {brief.get(f, '')}" for f in B.FIELDS)
    user += f"\nMEASUREMENTS: {measurements_line(width_mm, height_mm)}"
    parts = []
    for _ in range(2):  # if the model returns another number, ask once more
        parts = split_six(vision.complete(system, user))
        if len(parts) == 6:
            break
    if len(parts) != 6:
        raise ValueError(f"The model returned {len(parts)} prompts instead of 6. Try again or use a bigger model.")
    return [enforce(p) for p in parts]
