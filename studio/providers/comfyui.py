"""ComfyUI (free, local) as the image maker. You export a workflow from ComfyUI in API format
(Settings -> enable Dev mode -> "Save (API format)"), then put these markers where the app should plug in:

    "__PROMPT__"   the text prompt   (may be inside a longer string)
    "__IMAGE__"    the product photo (the LoadImage node's "image" value)
    "__IMAGE2__"   the model/box reference photo, if the workflow uses one
    "__SEED__"     a random number

The app uploads the photos, queues the workflow, waits, and downloads the first image it produced.
NOT TESTED against a real ComfyUI (only a fake server): free local models also struggle to keep a
piece of jewellery exactly as it is, so check results before trusting them."""
import json
import random
import time
import uuid
from pathlib import Path

import requests

from .base import ImageProvider, ProviderError


def _fill(node, values: dict):
    if isinstance(node, dict):
        return {k: _fill(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values) for v in node]
    if isinstance(node, str):
        if node == "__SEED__":
            return random.randint(1, 2**31 - 1)
        for marker, val in values.items():
            if marker in node:
                if val is None:
                    raise ProviderError(f"The workflow uses {marker} but no such photo was available for this tile.")
                node = node.replace(marker, val)
    return node


class ComfyUIImage(ImageProvider):
    def __init__(self, base_url: str, workflow_path: str, timeout: int = 900):
        self.base = base_url.rstrip("/")
        self.workflow_path, self.timeout = Path(workflow_path), timeout

    def _req(self, method, path, **kw):
        try:
            r = requests.request(method, self.base + path, timeout=120, **kw)
        except requests.RequestException as e:
            raise ProviderError(f"Can't reach ComfyUI at {self.base}. Is it running? ({e})") from e
        if r.status_code != 200:
            raise ProviderError(f"ComfyUI answered {r.status_code} on {path}: {r.text[:300]}")
        return r

    def generate(self, prompt, references):
        if not self.workflow_path.exists():
            raise ProviderError(f"Workflow file not found: {self.workflow_path}")
        try:
            wf = json.loads(self.workflow_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ProviderError(f"Workflow file is not valid JSON: {e}") from e
        names = []
        for i, data in enumerate(references[:2]):
            r = self._req("POST", "/upload/image", files={"image": (f"sku-{uuid.uuid4().hex[:8]}-{i}.png", data, "image/png")},
                          data={"overwrite": "true"})
            names.append(r.json().get("name"))
        values = {"__PROMPT__": prompt, "__IMAGE__": names[0] if names else None,
                  "__IMAGE2__": names[1] if len(names) > 1 else None}
        wf = _fill(wf, values)
        pid = self._req("POST", "/prompt", json={"prompt": wf, "client_id": uuid.uuid4().hex}).json().get("prompt_id")
        if not pid:
            raise ProviderError("ComfyUI did not accept the workflow.")
        end = time.time() + self.timeout
        while time.time() < end:
            hist = self._req("GET", f"/history/{pid}").json().get(pid)
            if hist:
                for out in (hist.get("outputs") or {}).values():
                    for im in out.get("images", []):
                        return self._req("GET", "/view", params={"filename": im["filename"],
                                         "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")}).content
                if (hist.get("status") or {}).get("status_str") == "error":
                    raise ProviderError("ComfyUI reported an error while running the workflow (see its console).")
            time.sleep(1.5)
        raise ProviderError("ComfyUI took too long. Check its console window.")
