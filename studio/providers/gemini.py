"""Google Gemini over REST. NOT TESTED against the real service yet (only against a fake server):
check the model names in .env against Google's current list when the owner's key is available."""
import base64
import re

import requests

from .base import ImageProvider, ProviderError, VisionProvider

BASE = "https://generativelanguage.googleapis.com/v1beta"


def _post(model: str, key: str, parts: list, system: str | None, want_image: bool, timeout: int = 240) -> dict:
    body = {"contents": [{"role": "user", "parts": parts}]}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if want_image:
        body["generationConfig"] = {"responseModalities": ["IMAGE"]}
    try:
        r = requests.post(f"{BASE}/models/{model}:generateContent", json=body,
                          headers={"x-goog-api-key": key}, timeout=timeout)
    except requests.RequestException as e:
        raise ProviderError(f"Can't reach Gemini: {e}") from e
    if r.status_code != 200:
        raise ProviderError(f"Gemini answered {r.status_code}: {r.text[:300].replace(key, '***')}")
    return r.json()


def _img_part(data: bytes) -> dict:
    return {"inlineData": {"mimeType": "image/png" if data[:4] == b"\x89PNG" else "image/jpeg",
                           "data": base64.b64encode(data).decode()}}


class GeminiVision(VisionProvider):
    def __init__(self, key: str, model: str):
        if not key:
            raise ProviderError("GEMINI_API_KEY is empty.")
        self.key, self.model = key, model

    def complete(self, system, user, images=None):
        parts = [{"text": user}] + [_img_part(i) for i in (images or [])]
        data = _post(self.model, self.key, parts, system, False)
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()
        except (KeyError, IndexError) as e:
            raise ProviderError(f"Unexpected Gemini reply: {str(data)[:200]}") from e


def _find_image(obj) -> bytes | None:
    """First base64 string anywhere in a JSON reply that decodes to a PNG/JPEG/WEBP. Tolerant on purpose:
    Google's image reply shape has changed before, so we look for the picture instead of a fixed path."""
    if isinstance(obj, str):
        if len(obj) > 200 and re.fullmatch(r"[A-Za-z0-9+/=\s_-]+", obj):
            try:
                raw = base64.b64decode(obj, validate=False)
            except Exception:
                return None
            if raw[:4] == b"\x89PNG" or raw[:2] == b"\xff\xd8" or raw[:4] == b"RIFF":
                return raw
        return None
    if isinstance(obj, dict):
        for v in obj.values():
            r = _find_image(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_image(v)
            if r:
                return r
    return None


def _mime(data: bytes) -> str:
    return "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"


class GeminiImage(ImageProvider):
    """Nano Banana family. Tries the newer Interactions API first (what Google's image docs show now),
    then without the optional size settings, then the older generateContent route."""

    def __init__(self, key: str, model: str):
        if not key:
            raise ProviderError("GEMINI_API_KEY is empty.")
        self.key, self.model = key, model

    def _interactions(self, prompt, references, with_format: bool) -> dict:
        body = {"model": self.model,
                "input": [{"type": "text", "text": prompt}] +
                         [{"type": "image", "mime_type": _mime(r), "data": base64.b64encode(r).decode()} for r in references]}
        if with_format:
            body["response_format"] = {"type": "image", "aspect_ratio": "1:1", "image_size": "1K"}
        try:
            r = requests.post(f"{BASE}/interactions", json=body, headers={"x-goog-api-key": self.key}, timeout=300)
        except requests.RequestException as e:
            raise ProviderError(f"Can't reach Gemini: {e}") from e
        if r.status_code != 200:
            raise ProviderError(f"Gemini answered {r.status_code}: {r.text[:300].replace(self.key, '***')}")
        return r.json()

    def generate(self, prompt, references):
        errors = []
        for with_format in (True, False):
            try:
                img = _find_image(self._interactions(prompt, references, with_format))
                if img:
                    return img
                errors.append("reply had no image")
            except ProviderError as e:
                errors.append(str(e))
                if "429" in str(e) or "403" in str(e) or "402" in str(e):
                    raise            # quota / billing / permission: another route won't help
        try:                          # older route
            parts = [{"text": prompt}] + [_img_part(r) for r in references]
            img = _find_image(_post(self.model, self.key, parts, None, True))
            if img:
                return img
            errors.append("generateContent reply had no image")
        except ProviderError as e:
            errors.append(str(e))
        raise ProviderError("Gemini could not make the image. " + " | ".join(errors[-3:]))
