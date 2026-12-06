"""Local model through Ollama's HTTP API (no extra package needed).
Ollama understands photos (vision) but does not make images: use mock / Gemini for that."""
import base64

import requests

from .base import ProviderError, VisionProvider


class OllamaVision(VisionProvider):
    def __init__(self, base_url: str, model: str, timeout: int = 600):
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout

    def complete(self, system, user, images=None):
        msg = {"role": "user", "content": user}
        if images:
            msg["images"] = [base64.b64encode(i).decode() for i in images]
        body = {"model": self.model, "stream": False,
                "messages": [{"role": "system", "content": system}, msg]}
        try:
            r = requests.post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
        except requests.RequestException as e:
            raise ProviderError(f"Can't reach Ollama at {self.base_url}. Is it running? ({e})") from e
        if r.status_code != 200:
            raise ProviderError(f"Ollama answered {r.status_code}: {r.text[:200]}")
        return (r.json().get("message") or {}).get("content", "").strip()
