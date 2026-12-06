import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from studio import auth, brief as B, db, export, pipeline, writer
from studio.providers.base import ProviderError
from studio.providers.mock import MOCK_BRIEF, MockImage, MockVision
from studio.providers.ollama import OllamaVision


def test_parse_brief_and_wrapped_lines():
    b = B.parse_brief(MOCK_BRIEF + "\n**QUOTE**: x")  # stray markdown must not break parsing
    assert b["NAME"] == "Floral Ruby Stud Earrings" and not B.missing_fields(b)
    b2 = B.parse_brief("NAME: Ring\nBENEFIT: first line\nsecond line")
    assert b2["BENEFIT"] == "first line second line"
    assert "CATEGORY" in B.missing_fields(b2)


def test_size_class_from_weight():
    assert B.size_class(2.9) == "small" and B.size_class(3) == "medium"
    assert B.size_class(8) == "medium" and B.size_class(8.01) == "large"
    assert B.size_class(None, 5) == "medium" and B.size_class(None) is None


def test_tag_json_with_chatter():
    d = B.parse_json_object('Sure! {"gross_weight_g": 3.05, "purity": "916"} hope that helps')
    assert d["gross_weight_g"] == 3.05 and B.parse_json_object("no json") == {}


def test_enforce_adds_sentence_and_tail():
    p = writer.enforce("A ring on white.")
    assert writer.SOURCE_SENTENCE in p and p.endswith(writer.TAIL)
    assert writer.enforce(p) == p   # idempotent


def test_six_prompts_and_wrong_count():
    ps = writer.write_prompts(MockVision(), B.parse_brief(MOCK_BRIEF), 12, 14)
    assert len(ps) == 6 and all(p.endswith(writer.TAIL) for p in ps)

    class Bad(MockVision):
        def complete(self, system, user, images=None):
            return "one*two"
    with pytest.raises(ValueError):
        writer.write_prompts(Bad(), B.parse_brief(MOCK_BRIEF))


def test_measurements_line():
    assert writer.measurements_line(12, 14) == "width 12 mm, height 14 mm"
    assert writer.measurements_line(12, None) == "not measured"


def test_fixed_prompts_match_client_text():
    t = writer.load_prompt("image_prompt_writer.txt")
    assert "Write exactly six prompts" in t and "single source of truth" in t
    assert writer.load_prompt("listing_brief.txt").startswith("Study the attached product photo")


def test_auth_hash_and_login():
    h = auth.hash_password("correct horse")
    assert auth.check_password("correct horse", h) and not auth.check_password("nope", h)
    db.create_user("Kumar", "password123")
    assert db.login("kumar", "password123")["username"] == "kumar"
    assert db.login("kumar", "wrong") is None
    for _ in range(4):   # 5 wrong tries in total
        db.login("kumar", "wrong")
    with pytest.raises(PermissionError):
        db.login("kumar", "password123")     # locked out, even with the right password
    auth.clear_failures("kumar")


def test_full_flow_with_skips_then_all_six(photo):
    v, img = MockVision(), MockImage()
    sku = pipeline.analyse(v, photo, "kumar", "ring.png")
    p = db.get_product(sku)
    assert sku.startswith("Item") or sku[0].isupper()
    pipeline.write_six_prompts(v, sku)
    res = pipeline.make_all_tiles(img, sku)
    assert res["main"] == "ok" and res["features"] == "ok"
    assert res["size"] == res["box"] == res["home"] == res["onthego"] == "skipped"   # nothing supplied yet
    assert "box photo" in db.get_tiles(sku)["box"]["note"]

    # owner confirms details and the store supplies its photos
    db.update_product(sku, width_mm=12, height_mm=14, size_class="medium", weights_verified=1)
    cat = db.get_product(sku)["category"]
    (pipeline.REF_DIR / cat).mkdir(parents=True, exist_ok=True)
    (pipeline.REF_DIR / cat / "medium.jpg").write_bytes(photo)
    (pipeline.REF_DIR / "boxes").mkdir(parents=True, exist_ok=True)
    kind = pipeline.BOX_FOR.get(cat, "small")
    (pipeline.REF_DIR / "boxes" / f"{kind}.jpg").write_bytes(photo)
    pipeline.BOX_FOR.setdefault(cat, kind)
    res = pipeline.make_all_tiles(img, sku)
    assert set(res.values()) == {"ok"}, res
    from PIL import Image
    t = db.get_tiles(sku)["main"]["path"]
    assert Image.open(t).size == (1024, 1024)

    out = export.build_catalogue(pipeline.DATA_DIR / "c.xlsx")
    from openpyxl import load_workbook
    ws = load_workbook(out).active
    assert ws.max_row >= 2 and ws["A2"].value


def test_skus_increment(photo):
    a = pipeline.analyse(MockVision(), photo, "u")
    b = pipeline.analyse(MockVision(), photo, "u")
    assert a != b


class FakeOllama(BaseHTTPRequestHandler):
    seen = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.seen = body
        if body["model"] == "broken":
            self.send_response(500); self.end_headers(); self.wfile.write(b"boom"); return
        out = json.dumps({"message": {"role": "assistant", "content": MOCK_BRIEF}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def test_ollama_provider_against_fake_server(photo):
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    out = OllamaVision(url, "qwen").complete("sys", "user", [photo])
    assert out.startswith("NAME:")
    s = FakeOllama.seen
    assert s["stream"] is False and s["messages"][0]["role"] == "system" and s["messages"][1]["images"]
    with pytest.raises(ProviderError):
        OllamaVision(url, "broken").complete("s", "u")
    with pytest.raises(ProviderError):
        OllamaVision("http://127.0.0.1:1", "x", timeout=2).complete("s", "u")
    srv.shutdown()


def test_provider_factory(monkeypatch):
    from studio import providers
    monkeypatch.setenv("IMAGE_PROVIDER", "ollama")
    with pytest.raises(ProviderError):
        providers.get_image()
    monkeypatch.setenv("VISION_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with pytest.raises(ProviderError):
        providers.get_vision()


def test_delete_tile_and_product_and_sku_not_reused(photo):
    v, img = MockVision(), MockImage()
    sku = pipeline.analyse(v, photo, "asha")
    pipeline.write_six_prompts(v, sku)
    pipeline.make_all_tiles(img, sku)
    main = db.get_tiles(sku)["main"]["path"]
    from pathlib import Path
    assert Path(main).exists()
    with pytest.raises(PermissionError):
        pipeline.delete_tile(sku, "main", "someone-else", "employee")   # not theirs
    pipeline.delete_tile(sku, "main", "asha", "employee")
    assert not Path(main).exists() and "main" not in db.get_tiles(sku)

    raw = db.get_product(sku)["raw_path"]
    with pytest.raises(PermissionError):
        pipeline.delete_product(sku, "someone-else", "employee")
    pipeline.delete_product(sku, "boss", "admin")                       # admin may delete anything
    assert db.get_product(sku) is None and not Path(raw).exists()
    assert not (pipeline.DATA_DIR / "products" / sku).exists()
    again = pipeline.analyse(v, photo, "asha")
    assert again != sku                                                 # the number is not handed out again


def test_signup_needs_admin_approval():
    assert db.request_signup("Priya.S", "longpassword1") is None
    assert db.request_signup("priya.s", "another-pass1")                 # duplicate ID refused
    assert db.request_signup("a", "longpassword1")                        # bad ID
    assert db.request_signup("newperson", "short")                        # short password
    assert [r["username"] for r in db.list_requests()] == ["priya.s"]
    assert db.get_user("priya.s") is None                                 # not an account yet
    with pytest.raises(db.PendingApproval):                               # right password, not approved
        db.login("priya.s", "longpassword1")
    assert db.login("priya.s", "wrong-password") is None                  # wrong one reveals nothing
    db.approve_request("priya.s")
    assert db.login("priya.s", "longpassword1")["role"] == "employee"
    assert db.list_requests() == []


def test_reject_and_admin_management():
    db.request_signup("spammer", "longpassword1")
    db.reject_request("spammer")
    assert db.login("spammer", "longpassword1") is None
    db.create_user("boss", "bosspass123", "admin")
    # the only active admin can't be removed; others can
    for u in db.list_users():
        if u["role"] == "admin" and u["username"] != "boss":
            db.set_user_role(u["username"], "employee")
    with pytest.raises(ValueError):
        db.set_user_active("boss", False)
    with pytest.raises(ValueError):
        db.set_user_role("boss", "employee")
    db.create_user("temp", "temppass123")
    db.set_user_active("temp", False)
    assert db.login("temp", "temppass123") is None                        # deactivated can't sign in
    db.set_user_active("temp", True)
    db.reset_password("temp", "brandnewpass1")
    assert db.login("temp", "brandnewpass1") and db.login("temp", "temppass123") is None
    with pytest.raises(ValueError):
        db.reset_password("temp", "short")


# ---------------------------------------------------------------- free OCR weights
def test_parse_weights_variants():
    from studio import ocr
    assert ocr.parse_weights("KN GOLD\n3.050 G.WT\nNET WT 2.980 G\n916 HALLMARK") == \
        {"gross_weight_g": 3.05, "net_weight_g": 2.98, "purity": "916"}
    assert ocr.parse_weights("GROSS WT: 5,25 GMS  STONE WT 0.120 22KT") == \
        {"gross_weight_g": 5.25, "stone_weight_g": 0.12, "purity": "22K"}
    assert ocr.parse_weights("G.WT 12.4  NET.WT 11.9") == {"gross_weight_g": 12.4, "net_weight_g": 11.9}
    assert ocr.parse_weights("Price 3.05  size 750") == {}          # unlabelled numbers are ignored
    assert ocr.parse_weights("") == {}


def test_ocr_overrides_model_guess(photo, monkeypatch):
    from studio import ocr as ocr_mod

    class V(MockVision):
        def complete(self, system, user, images=None):
            if "JSON" in system:
                return '{"category":"earring","gross_weight_g": 9.9}'    # model guesses wrong
            return super().complete(system, user, images)
    monkeypatch.setattr(ocr_mod, "read_text", lambda b: "3.050 G.WT\nNET WT 2.980 G")
    sku = pipeline.analyse(V(), photo, "u")
    p = db.get_product(sku)
    tag = json.loads(p["tag"])
    assert tag["gross_weight_g"] == 3.05 and tag["ocr_used"] and p["size_class"] == "medium"


def test_ocr_off_is_harmless(photo, monkeypatch):
    from studio import ocr as ocr_mod
    monkeypatch.setenv("OCR_ENGINE", "off")
    assert ocr_mod.read_text(photo) == ""


# ---------------------------------------------------------------- fake Gemini / ComfyUI servers
import base64
import io

from PIL import Image as _I


def _png():
    b = io.BytesIO(); _I.new("RGB", (64, 64), (10, 200, 30)).save(b, "PNG"); return b.getvalue()


def _serve(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def test_gemini_image_interactions_then_fallback(monkeypatch):
    from studio.providers import gemini
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            if self.path.endswith("/interactions"):
                if "response_format" in body:                       # pretend the optional field is rejected
                    self.send_response(400); self.end_headers(); self.wfile.write(b"bad field"); return
                out = {"output_image": {"data": base64.b64encode(_png()).decode()}}
            else:
                out = {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(_png()).decode()}}]}}]}
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps(out).encode())

        def log_message(self, *a):
            pass
    srv, url = _serve(H)
    monkeypatch.setattr(gemini, "BASE", url)
    img = gemini.GeminiImage("k", "gemini-nano-banana-2.1").generate("a ring", [_png()])
    assert img[:4] == b"\x89PNG"
    first = [b for p, b in seen if p.endswith("/interactions")]
    assert "response_format" in first[0] and "response_format" not in first[1]   # retried without it
    assert first[0]["model"] == "gemini-nano-banana-2.1"
    assert first[0]["input"][0] == {"type": "text", "text": "a ring"} and first[0]["input"][1]["type"] == "image"
    srv.shutdown()


def test_gemini_quota_error_is_not_retried(monkeypatch):
    from studio.providers import gemini
    calls = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"])); calls.append(self.path)
            self.send_response(429); self.end_headers(); self.wfile.write(b"quota")
        def log_message(self, *a):
            pass
    srv, url = _serve(H)
    monkeypatch.setattr(gemini, "BASE", url)
    with pytest.raises(ProviderError, match="429"):
        gemini.GeminiImage("k", "m").generate("x", [])
    assert len(calls) == 1
    srv.shutdown()


def test_comfyui_provider_fills_markers_and_downloads(tmp_path):
    from studio.providers.comfyui import ComfyUIImage
    sent = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers["Content-Length"]); raw = self.rfile.read(n)
            if self.path == "/upload/image":
                sent.setdefault("uploads", 0); sent["uploads"] += 1
                out = {"name": f"up{sent['uploads']}.png"}
            else:
                sent["prompt"] = json.loads(raw)["prompt"]; out = {"prompt_id": "abc"}
            self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(out).encode())

        def do_GET(self):
            self.send_response(200); self.end_headers()
            if self.path.startswith("/history/abc"):
                self.wfile.write(json.dumps({"abc": {"outputs": {"9": {"images": [{"filename": "o.png", "subfolder": "", "type": "output"}]}}}}).encode())
            else:
                self.wfile.write(_png())
        def log_message(self, *a):
            pass
    srv, url = _serve(H)
    wf = tmp_path / "wf.json"
    wf.write_text(json.dumps({"3": {"inputs": {"text": "Studio photo: __PROMPT__", "seed": "__SEED__"}},
                              "4": {"inputs": {"image": "__IMAGE__"}}, "5": {"inputs": {"image": "__IMAGE2__"}}}))
    img = ComfyUIImage(url, str(wf), timeout=20).generate("a gold ring", [_png(), _png()])
    assert img[:4] == b"\x89PNG" and sent["uploads"] == 2
    s = sent["prompt"]
    assert s["3"]["inputs"]["text"] == "Studio photo: a gold ring" and isinstance(s["3"]["inputs"]["seed"], int)
    assert s["4"]["inputs"]["image"] == "up1.png" and s["5"]["inputs"]["image"] == "up2.png"
    with pytest.raises(ProviderError, match="__IMAGE2__"):               # workflow wants a 2nd photo, none given
        ComfyUIImage(url, str(wf), timeout=5).generate("x", [_png()])
    with pytest.raises(ProviderError, match="not found"):
        ComfyUIImage(url, str(tmp_path / "missing.json")).generate("x", [])
    with pytest.raises(ProviderError, match="Can't reach"):
        ComfyUIImage("http://127.0.0.1:1", str(wf), timeout=2).generate("x", [_png()])
    srv.shutdown()


def test_factory_comfyui(monkeypatch):
    from studio import providers
    monkeypatch.setenv("IMAGE_PROVIDER", "comfyui")
    assert providers.get_image().__class__.__name__ == "ComfyUIImage"


def test_ocr_new_and_old_package_shapes(monkeypatch, photo):
    import sys
    import types
    from studio import ocr as o
    monkeypatch.setenv("OCR_ENGINE", "auto")
    monkeypatch.setattr(o, "_engine", None)
    monkeypatch.setitem(sys.modules, "onnxruntime", types.ModuleType("onnxruntime"))
    new = types.ModuleType("rapidocr")
    new.RapidOCR = lambda: (lambda arr: types.SimpleNamespace(txts=("3.050 G.WT", "NET WT 2.980 G")))
    monkeypatch.setitem(sys.modules, "rapidocr", new)
    assert o.available() and o.read_text(photo).splitlines() == ["3.050 G.WT", "NET WT 2.980 G"]

    monkeypatch.setattr(o, "_engine", None)
    monkeypatch.setitem(sys.modules, "rapidocr", None)          # new package missing -> import fails
    old = types.ModuleType("rapidocr_onnxruntime")
    old.RapidOCR = lambda: (lambda arr: ([[[0, 0], "3.050 G.WT", 0.9], [[0, 1], "916 HALLMARK", 0.9]], [0.1]))
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", old)
    assert o.read_text(photo).splitlines() == ["3.050 G.WT", "916 HALLMARK"]

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", None)
    assert not o.available() and o.read_text(photo) == ""        # nothing installed: harmless
