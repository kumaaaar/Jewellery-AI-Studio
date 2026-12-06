"""No-cost stand-ins so the whole app can be built and tested without any API key."""
import io
import re

from PIL import Image, ImageDraw

from .base import ImageProvider, VisionProvider

MOCK_BRIEF = """NAME: Floral Ruby Stud Earrings
CATEGORY: gold stud earrings for everyday and festive wear
AUDIENCE: women who like traditional gold jewellery with a little colour
FEATURES: ruby-pink centre stone; floral filigree petals; white stone accents; antique gold finish
BENEFIT: adds a touch of colour to any outfit, from office wear to a festive saree
SIZE: about 12 mm wide, similar to a small button
BOX: pair of stud earrings, push-back clasps, jewellery pouch
SCENES: a woman getting ready at a dressing table by a window; a woman laughing with friends at an outdoor cafe
DETAIL: the ruby-pink centre stone in its beaded filigree setting
QUOTE: Everyday gold, made to be noticed"""


class MockVision(VisionProvider):
    """Returns a canned brief, or six canned prompts when asked for prompts."""

    def complete(self, system, user, images=None):
        if "exactly six prompts" in system:
            name = re.search(r"NAME:\s*(.+)", user)
            n = name.group(1).strip() if name else "the product"
            return "*".join(f"Mock prompt {i} for {n}. photorealistic; 1024 by 1024 pixel square composition; sRGB color; no watermark"
                            for i in range(1, 7))
        return MOCK_BRIEF


class MockImage(ImageProvider):
    def generate(self, prompt, references):
        img = Image.new("RGB", (1024, 1024), "white")
        d = ImageDraw.Draw(img)
        if references:
            try:
                ref = Image.open(io.BytesIO(references[0])).convert("RGB")
                ref.thumbnail((700, 700))
                img.paste(ref, ((1024 - ref.width) // 2, (1024 - ref.height) // 2))
            except Exception:
                pass
        d.text((20, 20), "MOCK IMAGE - " + prompt[:60], fill="black")
        out = io.BytesIO()
        img.save(out, "JPEG", quality=90)
        return out.getvalue()
