"""Streamlit UI (thin: all the logic is in studio/). Run:  streamlit run app.py"""
import io
import json
import zipfile
from pathlib import Path

import streamlit as st

from studio import brief as B
from studio import db, export, pipeline, writer
from studio.config import DATA_DIR, env
from studio.providers import ProviderError, get_image, get_vision

st.set_page_config(page_title="Jewellery AI Studio", page_icon="💍", layout="wide")

# ---------------------------------------------------------------- login (accounts need admin approval)
if "user" not in st.session_state:
    st.title("Jewellery AI Studio")
    tab_in, tab_new = st.tabs(["Sign in", "Request an account"])
    with tab_in:
        with st.form("login"):
            u = st.text_input("Login ID")
            p = st.text_input("Password", type="password")
            go = st.form_submit_button("Sign in")
        if go:
            try:
                row = db.login(u, p)
                if row:
                    st.session_state.user, st.session_state.role = row["username"], row["role"]
                    st.rerun()
                else:
                    st.error("Wrong login ID or password.")
            except db.PendingApproval as e:
                st.info(str(e))
            except PermissionError as e:
                st.error(str(e))
    with tab_new:
        st.caption("Choose a login ID and password. You can sign in once the administrator approves the request.")
        with st.form("signup"):
            nu = st.text_input("Login ID you want")
            np1 = st.text_input("Password (8+ characters)", type="password")
            np2 = st.text_input("Repeat password", type="password")
            send = st.form_submit_button("Send request")
        if send:
            if np1 != np2:
                st.error("The two passwords don't match.")
            else:
                err = db.request_signup(nu, np1)
                st.error(err) if err else st.success("Request sent. Ask the administrator to approve it.")
    st.stop()

user = st.session_state.user
_acct = db.get_user(user)
if not _acct or not _acct["active"]:   # deactivated or removed while signed in
    st.session_state.clear()
    st.rerun()
st.session_state.role = _acct["role"]
st.sidebar.write(f"Signed in as **{user}**")
if st.sidebar.button("Sign out"):
    st.session_state.clear()
    st.rerun()
from studio import ocr as _ocr
st.sidebar.caption(f"Vision: {env('VISION_PROVIDER', 'mock')} · Images: {env('IMAGE_PROVIDER', 'mock')} · "
                   f"Tag OCR: {'on' if _ocr.available() else 'off'}")
_pages = ["Process", "Catalogue", "Reference photos"] + (["Admin"] if st.session_state.role == "admin" else [])
_pending = len(db.list_requests()) if st.session_state.role == "admin" else 0
page = st.sidebar.radio("Go to", _pages,
                        format_func=lambda x: f"Admin ({_pending} waiting)" if x == "Admin" and _pending else x)
role = st.session_state.get("role", "employee")


def guard(fn):
    try:
        return fn()
    except (ProviderError, ValueError) as e:
        st.error(str(e))


# ---------------------------------------------------------------- Process
if page == "Process":
    st.header("1. Upload a jewellery photo")
    up = st.file_uploader("Photo with its tag", type=["png", "jpg", "jpeg"])
    if up and st.button("Read photo and write the brief"):
        with st.spinner("Reading the photo..."):
            sku = guard(lambda: pipeline.analyse(get_vision(), up.getvalue(), user, up.name))
        if sku:
            st.session_state.sku = sku
    # Reopen earlier work: everything is saved in the database, nothing is lost on sign-out.
    existing = db.list_products()
    if existing:
        labels = {r["sku"]: f"{r['sku']} · {r['category']} · {r['status']} · by {r['created_by']}" for r in existing}
        keys = [""] + list(labels)
        cur = st.session_state.get("sku", "")
        pick = st.selectbox("Or open an earlier product", keys, index=keys.index(cur) if cur in keys else 0,
                            format_func=lambda k: "Choose..." if not k else labels[k])
        if pick and pick != cur:
            st.session_state.sku = pick
            st.rerun()
    sku = st.session_state.get("sku")
    if sku and not db.get_product(sku):   # deleted meanwhile
        st.session_state.pop("sku", None)
        sku = None
    if sku:
        p = db.get_product(sku)
        brief, tag = json.loads(p["brief"]), json.loads(p["tag"])
        st.header(f"2. Check the details: {sku}")
        c1, c2 = st.columns([1, 2])
        c1.image(p["raw_path"], caption="Original")
        with c2:
            st.subheader("Printed on the tag (verify against the photo)")
            w1, w2, w3 = st.columns(3)
            gross = w1.number_input("Gross wt (g)", value=float(tag.get("gross_weight_g") or 0), step=0.01, format="%.3f")
            net = w2.number_input("Net wt (g)", value=float(tag.get("net_weight_g") or 0), step=0.01, format="%.3f")
            purity = w3.text_input("Purity (only if printed)", value=tag.get("purity") or "")
            supplier = st.text_input("Supplier", value=tag.get("supplier") or "")
            m1, m2 = st.columns(2)
            width = m1.number_input("Width (mm), measured", value=float(p["width_mm"] or 0), step=0.5)
            height = m2.number_input("Height (mm), measured", value=float(p["height_mm"] or 0), step=0.5)
            edited = {f: st.text_area(f, value=brief.get(f, ""), height=70) for f in B.FIELDS}
            ok = st.checkbox("I checked the weights, purity and details against the real piece")
        if st.button("Save and write the 6 prompts", disabled=not ok):
            tag.update(gross_weight_g=gross or None, net_weight_g=net or None, purity=purity or None, supplier=supplier or None)
            db.update_product(sku, brief=edited, tag=tag, weights_verified=1, width_mm=width or None,
                              height_mm=height or None, size_class=B.size_class(gross, net))
            with st.spinner("Writing prompts..."):
                guard(lambda: pipeline.write_six_prompts(get_vision(), sku))
            st.rerun()
        if p["prompts"]:
            st.header("3. Prompts and images")
            for name, pr in zip(writer.SLOT_NAMES.values(), json.loads(p["prompts"])):
                with st.expander(name):
                    st.write(pr)
            if st.button("Make the 6 images"):
                with st.spinner("Generating..."):
                    guard(lambda: pipeline.make_all_tiles(get_image(), sku))
                st.rerun()
            for slot, t in db.get_tiles(sku).items():
                if t["status"] == "ok":
                    st.image(t["path"], caption=writer.SLOT_NAMES[slot], width=300)
                    if st.button(f"Delete this image ({writer.SLOT_NAMES[slot]})", key=f"dt{slot}"):
                        guard(lambda: pipeline.delete_tile(sku, slot, user, role))
                        st.rerun()
                else:
                    st.warning(f"{writer.SLOT_NAMES[slot]} not made: {t['note']}")
        st.divider()
        with st.expander("Delete this product"):
            st.warning(f"This permanently removes {sku}: its details, prompts, images and photo.")
            sure = st.checkbox(f"Yes, delete {sku}", key=f"sure{sku}")
            if st.button("Delete product", disabled=not sure):
                if guard(lambda: pipeline.delete_product(sku, user, role) or True):
                    st.session_state.pop("sku", None)
                    st.rerun()

# ---------------------------------------------------------------- Catalogue
elif page == "Catalogue":
    st.header("Catalogue")
    rows = db.list_products()
    st.dataframe([{"SKU": r["sku"], "Category": r["category"], "Size": r["size_class"], "Status": r["status"],
                   "Weights verified": bool(r["weights_verified"])} for r in rows])
    out = export.build_catalogue(DATA_DIR / "catalogue.xlsx")
    st.download_button("Download catalogue.xlsx", out.read_bytes(), "catalogue.xlsx")
    sel = st.selectbox("Download a product's images", [r["sku"] for r in rows] or [""])
    if sel:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for t in db.get_tiles(sel).values():
                if t["status"] == "ok":
                    z.write(t["path"], Path(t["path"]).name)
        st.download_button("Download images (.zip)", buf.getvalue(), f"{sel}.zip")

# ---------------------------------------------------------------- Reference photos
elif page == "Reference photos":
    st.header("Reference photos (upload once)")
    st.caption("Your shop's own photos, uploaded once and reused for every product. A model photo (one per "
               "category and size) is the person wearing a piece of that size: tiles 3 and 6 copy her and swap in "
               "your jewellery. A box photo is used as it is for tile 5. Without them those tiles are skipped.")
    cat = st.selectbox("Category", ["earring", "ring", "necklace", "pendant", "bracelet", "waistbelt"])
    for cls in ("small", "medium", "large"):
        saved = pipeline.REF_DIR / cat / f"{cls}.jpg"
        c1, c2 = st.columns([3, 1])
        with c1:
            f = st.file_uploader(f"Model photo: {cat}, {cls}" + ("  (saved)" if saved.exists() else ""),
                                 type=["jpg", "jpeg", "png"], key=f"m{cat}{cls}")
            if f:
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(f.getvalue())
                st.success("Saved")
        with c2:
            if saved.exists():
                st.image(str(saved), width=120)
                if st.button("Delete", key=f"dm{cat}{cls}"):
                    pipeline.delete_reference("model", cls, cat)
                    st.rerun()
    for kind in ("small", "long", "pendant"):
        saved = pipeline.REF_DIR / "boxes" / f"{kind}.jpg"
        c1, c2 = st.columns([3, 1])
        with c1:
            f = st.file_uploader(f"Box photo: {kind}" + ("  (saved)" if saved.exists() else ""),
                                 type=["jpg", "jpeg", "png"], key=f"b{kind}")
            if f:
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(f.getvalue())
                st.success("Saved")
        with c2:
            if saved.exists():
                st.image(str(saved), width=120)
                if st.button("Delete", key=f"db{kind}"):
                    pipeline.delete_reference("box", kind)
                    st.rerun()


# ---------------------------------------------------------------- Admin
elif page == "Admin" and role == "admin":
    st.header("Accounts")
    st.subheader("Requests waiting for approval")
    reqs = db.list_requests()
    if not reqs:
        st.caption("None.")
    for r in reqs:
        c1, c2, c3 = st.columns([3, 1, 1])
        c1.write(f"**{r['username']}**")
        if c2.button("Approve", key=f"ap{r['username']}"):
            db.approve_request(r["username"])
            st.rerun()
        if c3.button("Reject", key=f"rj{r['username']}"):
            db.reject_request(r["username"])
            st.rerun()

    st.subheader("Add an account directly")
    with st.form("adduser", clear_on_submit=True):
        a1, a2, a3 = st.columns(3)
        nu = a1.text_input("Login ID")
        npw = a2.text_input("Password (8+)", type="password")
        nrole = a3.selectbox("Role", ["employee", "admin"])
        if st.form_submit_button("Create"):
            err = db.validate_new_account(nu, npw)
            if err:
                st.error(err)
            else:
                db.create_user(nu.strip().lower(), npw, nrole)
                st.success(f"Created {nu.strip().lower()}")

    st.subheader("Existing accounts")
    for u in db.list_users():
        c1, c2, c3, c4 = st.columns([2, 1, 1, 2])
        c1.write(f"**{u['username']}**" + ("" if u["active"] else " (deactivated)"))
        c2.write(u["role"])
        if u["username"] != user:
            try:
                if c3.button("Deactivate" if u["active"] else "Activate", key=f"ac{u['username']}"):
                    db.set_user_active(u["username"], not u["active"])
                    st.rerun()
            except ValueError as e:
                st.error(str(e))
        with c4.popover("More"):
            newpw = st.text_input("New password", type="password", key=f"pw{u['username']}")
            if st.button("Set password", key=f"sp{u['username']}"):
                try:
                    db.reset_password(u["username"], newpw)
                    st.success("Password changed.")
                except ValueError as e:
                    st.error(str(e))
            if u["username"] != user and st.button("Make employee" if u["role"] == "admin" else "Make admin",
                                                    key=f"rl{u['username']}"):
                try:
                    db.set_user_role(u["username"], "employee" if u["role"] == "admin" else "admin")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))
