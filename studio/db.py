"""SQLite for development (single file). The same SQL moves to PostgreSQL later."""
import json
import re
import sqlite3
import time

from . import auth
from .config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  username TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'employee', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT UNIQUE, category TEXT, status TEXT, brief TEXT, tag TEXT,
  weights_verified INTEGER DEFAULT 0, width_mm REAL, height_mm REAL, size_class TEXT, prompts TEXT,
  created_by TEXT, created_at REAL, raw_path TEXT);
CREATE TABLE IF NOT EXISTS signup_requests(
  username TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, requested_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS counters(prefix TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tiles(
  product_id INTEGER, slot TEXT, path TEXT, status TEXT, note TEXT, PRIMARY KEY(product_id, slot));
"""
PREFIX = {"earring": "Earring", "ring": "Ring", "necklace": "Necklace", "pendant": "Pendant",
          "bracelet": "Bracelet", "waistbelt": "Waistbelt", "other": "Item"}


def conn(path=None):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path or DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def create_user(username, password, role="employee", path=None):
    with conn(path) as c:
        c.execute("INSERT OR REPLACE INTO users VALUES(?,?,?,1)", (username.lower(), auth.hash_password(password), role))


class PendingApproval(PermissionError):
    pass


def login(username, password, path=None):
    """Returns the user row, or None. Rate-limited, and deactivated accounts can't sign in."""
    if auth.locked_out(username):
        raise PermissionError("Too many wrong attempts. Wait 15 minutes.")
    with conn(path) as c:
        row = c.execute("SELECT * FROM users WHERE username=? AND active=1", (username.lower(),)).fetchone()
    if row and auth.check_password(password, row["pw_hash"]):
        auth.clear_failures(username)
        return row
    with conn(path) as c:   # right password but the admin has not approved the request yet
        req = c.execute("SELECT pw_hash FROM signup_requests WHERE username=?", (username.lower(),)).fetchone()
    if req and auth.check_password(password, req["pw_hash"]):
        raise PendingApproval("Your account request is waiting for the administrator's approval.")
    auth.record_failure(username)
    return None


def next_sku(category, path=None):
    """Running number per prefix that never goes backwards, so a deleted SKU is not handed out again."""
    prefix = PREFIX.get(category, "Item")
    with conn(path) as c:
        biggest = 0
        for (s,) in c.execute("SELECT sku FROM products WHERE sku LIKE ?", (prefix + "%",)):
            tail = s[len(prefix):]
            biggest = max(biggest, int(tail) if tail.isdigit() else 0)
        row = c.execute("SELECT n FROM counters WHERE prefix=?", (prefix,)).fetchone()
        n = max(biggest, row[0] if row else 0) + 1
        c.execute("INSERT OR REPLACE INTO counters VALUES(?,?)", (prefix, n))
    return f"{prefix}{n}"


def add_product(category, brief, tag, size_class, raw_path, user, path=None):
    sku = next_sku(category, path)
    with conn(path) as c:
        c.execute("INSERT INTO products(sku,category,status,brief,tag,size_class,created_by,created_at,raw_path)"
                  " VALUES(?,?,?,?,?,?,?,?,?)",
                  (sku, category, "brief", json.dumps(brief), json.dumps(tag), size_class, user, time.time(), str(raw_path)))
    return sku


def get_product(sku, path=None):
    with conn(path) as c:
        r = c.execute("SELECT * FROM products WHERE sku=?", (sku,)).fetchone()
    return dict(r) if r else None


def list_products(path=None):
    with conn(path) as c:
        return [dict(r) for r in c.execute("SELECT * FROM products ORDER BY id DESC")]


def update_product(sku, path=None, **fields):
    for k in ("brief", "tag", "prompts"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k])
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn(path) as c:
        c.execute(f"UPDATE products SET {cols} WHERE sku=?", (*fields.values(), sku))


def set_tile(sku, slot, tile_path, status, note="", path=None):
    p = get_product(sku, path)
    with conn(path) as c:
        c.execute("INSERT OR REPLACE INTO tiles VALUES(?,?,?,?,?)", (p["id"], slot, tile_path, status, note))


def get_tiles(sku, path=None):
    p = get_product(sku, path)
    with conn(path) as c:
        return {r["slot"]: dict(r) for r in c.execute("SELECT * FROM tiles WHERE product_id=?", (p["id"],))}


def delete_tile_row(sku, slot, path=None):
    p = get_product(sku, path)
    with conn(path) as c:
        c.execute("DELETE FROM tiles WHERE product_id=? AND slot=?", (p["id"], slot))


def delete_product_rows(sku, path=None):
    p = get_product(sku, path)
    with conn(path) as c:
        c.execute("DELETE FROM tiles WHERE product_id=?", (p["id"],))
        c.execute("DELETE FROM products WHERE id=?", (p["id"],))


# ---------------------------------------------------------------- accounts and sign-up requests
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,30}$")
MAX_PENDING = 50   # stops someone filling the list with junk requests


def validate_new_account(username, password, path=None):
    """Returns an error message, or None when the login ID and password are acceptable."""
    u = (username or "").strip().lower()
    if not USERNAME_RE.match(u):
        return "Login ID: 3 to 30 letters, numbers, dots, dashes or underscores."
    if len(password or "") < 8:
        return "Password must be at least 8 characters."
    with conn(path) as c:
        if c.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone() or \
                c.execute("SELECT 1 FROM signup_requests WHERE username=?", (u,)).fetchone():
            return "That login ID is already taken or waiting for approval."
    return None


def request_signup(username, password, path=None):
    """Anyone can ask; nothing works until an admin approves. Returns an error message or None."""
    err = validate_new_account(username, password, path)
    if err:
        return err
    with conn(path) as c:
        if c.execute("SELECT COUNT(*) FROM signup_requests").fetchone()[0] >= MAX_PENDING:
            return "Too many pending requests. Ask the administrator to clear them."
        c.execute("INSERT INTO signup_requests VALUES(?,?,?)",
                  (username.strip().lower(), auth.hash_password(password), time.time()))
    return None


def list_requests(path=None):
    with conn(path) as c:
        return [dict(r) for r in c.execute("SELECT username, requested_at FROM signup_requests ORDER BY requested_at")]


def approve_request(username, role="employee", path=None):
    with conn(path) as c:
        r = c.execute("SELECT * FROM signup_requests WHERE username=?", (username,)).fetchone()
        if not r:
            raise ValueError("No such request.")
        c.execute("INSERT OR REPLACE INTO users VALUES(?,?,?,1)", (r["username"], r["pw_hash"], role))
        c.execute("DELETE FROM signup_requests WHERE username=?", (username,))


def reject_request(username, path=None):
    with conn(path) as c:
        c.execute("DELETE FROM signup_requests WHERE username=?", (username,))


def list_users(path=None):
    with conn(path) as c:
        return [dict(r) for r in c.execute("SELECT username, role, active FROM users ORDER BY username")]


def get_user(username, path=None):
    with conn(path) as c:
        r = c.execute("SELECT username, role, active FROM users WHERE username=?", (username,)).fetchone()
    return dict(r) if r else None


def _active_admins(c):
    return c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]


def set_user_active(username, active, path=None):
    with conn(path) as c:
        u = c.execute("SELECT role, active FROM users WHERE username=?", (username,)).fetchone()
        if u and u["role"] == "admin" and u["active"] and not active and _active_admins(c) <= 1:
            raise ValueError("You can't deactivate the only administrator.")
        c.execute("UPDATE users SET active=? WHERE username=?", (1 if active else 0, username))


def set_user_role(username, role, path=None):
    with conn(path) as c:
        u = c.execute("SELECT role, active FROM users WHERE username=?", (username,)).fetchone()
        if u and u["role"] == "admin" and u["active"] and role != "admin" and _active_admins(c) <= 1:
            raise ValueError("You can't remove the only administrator's admin role.")
        c.execute("UPDATE users SET role=? WHERE username=?", (role, username))


def reset_password(username, new_password, path=None):
    if len(new_password or "") < 8:
        raise ValueError("Password must be at least 8 characters.")
    with conn(path) as c:
        c.execute("UPDATE users SET pw_hash=? WHERE username=?", (auth.hash_password(new_password), username))
