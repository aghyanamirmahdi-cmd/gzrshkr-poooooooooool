# -*- coding: utf-8 -*-
"""
لایه‌ی دیتابیس «کتابخانه اپلودی هوشمند» (SQLite، بدون وابستگی بیرونی).

ساختار محتوا یک درخت پوشه‌ی آزاد است: پوشه ← زیرپوشه ← ... ← فایل.
(در نسخه‌ی قبلی دانشگاه/ترم/درس ثابت بود؛ اینجا ادمین هر ساختاری که بخواهد می‌سازد.)
"""

import html as _html
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tehran")
DB_PATH = os.getenv("DB_PATH", "uploader.db")
MAX_DEPTH = 8

_lock = threading.RLock()
conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA foreign_keys=ON")


_NORM = str.maketrans("يكىۀة۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩\u200c", "یکیهه01234567890123456789 ")
# اعراب (فتحه، کسره، تشدید، ...)، خنجری و کشیده فقط برای جستجو حذف می‌شوند
_NORM.update({cp: None for cp in (*range(0x064B, 0x0660), 0x0670, 0x0640)})
_TAG_RE = re.compile(r"<[^>]*>")


def norm(s) -> str:
    """یکسان‌سازی متن برای جستجو (ی/ک عربی، ارقام، نیم‌فاصله، اعراب/کشیده)."""
    return str(s or "").translate(_NORM).lower()


def norm_html(s) -> str:
    """مثل norm ولی تگ‌های HTML (مثلاً <a href=...>) را قبلش برمی‌دارد؛ کپشن‌ها به‌صورت HTML ذخیره می‌شوند
    و جستجوی «href»، «http» یا «b» نباید به‌خاطر خودِ تگ‌ها فایل پیدا کند."""
    return norm(_html.unescape(_TAG_RE.sub("", str(s or ""))))


conn.create_function("norm", 1, norm)
conn.create_function("norm_html", 1, norm_html)


def now_str() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def q(sql, params=(), one=False, all_=False):
    with _lock:
        cur = conn.cursor()
        cur.execute(sql, params)
        if one:
            return cur.fetchone()
        if all_:
            return cur.fetchall()
        conn.commit()
        return cur.lastrowid


def init():
    with _lock:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT DEFAULT '',
            first_name TEXT DEFAULT '',
            created_at TEXT DEFAULT '',
            last_seen TEXT DEFAULT '',
            banned INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER NOT NULL,
            node_id INTEGER NOT NULL DEFAULT 0,      -- 0 = دسترسی به همه‌ی پوشه‌ها
            added_at TEXT DEFAULT '',
            PRIMARY KEY (user_id, node_id)
        );
        CREATE TABLE IF NOT EXISTS nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            parent_id INTEGER NOT NULL DEFAULT 0,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            active INTEGER DEFAULT 1,
            sort_order INTEGER DEFAULT 0,
            created_at TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_nodes_parent ON nodes(parent_id);
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_id INTEGER NOT NULL DEFAULT 0,
            file_id TEXT NOT NULL,
            unique_id TEXT DEFAULT '',
            kind TEXT DEFAULT 'document',
            name TEXT DEFAULT '',
            caption TEXT DEFAULT '',
            mime TEXT DEFAULT '',
            size INTEGER DEFAULT 0,
            uploader_id INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1,
            sort_order INTEGER DEFAULT 0,
            downloads INTEGER DEFAULT 0,
            created_at TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_files_node ON files(node_id);
        CREATE TABLE IF NOT EXISTS pending_delete (
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            delete_at REAL NOT NULL,
            tries INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (chat_id, message_id)
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS state (
            user_id INTEGER PRIMARY KEY,
            state TEXT DEFAULT '',
            data TEXT DEFAULT '{}',
            ts REAL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER UNIQUE NOT NULL,
            username TEXT DEFAULT '',
            title TEXT DEFAULT '',
            link TEXT DEFAULT '',
            active INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL,                     -- open / download / search
            node_id INTEGER DEFAULT 0,
            file_id INTEGER DEFAULT 0,
            day TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_events_kind_day ON events(kind, day);
        """)
        try:                                      # دیتابیس‌های قدیمی ستون tries را ندارند
            conn.execute("ALTER TABLE pending_delete ADD COLUMN tries INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass
        conn.commit()


# ---------------------------------------------------------------- تنظیمات
DEFAULTS = {
    "welcome_text": "👋 سلام {name}!\nبه <b>{bot}</b> خوش اومدی.\nاز منوی زیر فایل‌های مورد نظرت را پیدا کن 👇",
    "bot_name": "کتابخانه اپلودی هوشمند",
    "about_text": "این ربات مجموعه‌ای دسته‌بندی‌شده از فایل‌هاست. وارد پوشه‌ها شو و هر فایلی را با یک کلیک دریافت کن.",
    "support_text": "",
    "caption_tpl": "📄 <b>{name}</b>\n📁 {folder}\n{caption}",
    "maintenance_text": "🛠 ربات موقتاً در حال به‌روزرسانی است. کمی بعد دوباره سر بزن.",
    "join_text": "🔐 برای استفاده از ربات، ابتدا در کانال‌های زیر عضو شو:",
    "btn_browse": "📚 کتابخانه فایل‌ها",
    "btn_search": "🔎 جستجو",
    "btn_about": "ℹ️ درباره",
    "btn_support": "📞 پشتیبانی",
    "protect_content": "0",      # جلوگیری از فوروارد/ذخیره‌ی فایل ارسالی
    "autodelete_sec": "0",       # حذف خودکار فایل ارسالی از چت کاربر (۰ = خاموش)
    "page_size": "8",
    "allow_search": "1",
    "allow_send_all": "1",
    "show_size": "1",
    "show_counts": "0",          # نمایش تعداد دانلود کنار فایل
    "bot_on": "1",               # خاموش = حالت تعمیر برای کاربران عادی
    "join_enabled": "1",         # قفل عضویت اجباری (کلی)
    "notify_admins_new_user": "0",
    "backup_interval_min": "180",  # فاصله‌ی بک‌آپ خودکار به دقیقه (۰ = خاموش)
}


def get(key, default=None):
    row = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    if row is not None and row["value"] is not None:
        return row["value"]
    return DEFAULTS.get(key, "" if default is None else default)


def has(key) -> bool:
    return q("SELECT 1 FROM settings WHERE key=?", (key,), one=True) is not None


def put(key, value):
    q("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def reset(key):
    q("DELETE FROM settings WHERE key=?", (key,))


def flag(key) -> bool:
    return get(key) == "1"


def toggle(key) -> bool:
    new = "0" if flag(key) else "1"
    put(key, new)
    return new == "1"


def get_int(key, lo=0, hi=10**9) -> int:
    try:
        v = int(get(key))
    except Exception:
        v = int(DEFAULTS.get(key, 0))
    return max(lo, min(hi, v))


# ---------------------------------------------------------------- وضعیت گفتگو
def set_state(uid, state, data=None):
    q("INSERT INTO state(user_id,state,data,ts) VALUES(?,?,?,?) "
      "ON CONFLICT(user_id) DO UPDATE SET state=excluded.state,data=excluded.data,ts=excluded.ts",
      (uid, state, json.dumps(data or {}, ensure_ascii=False), time.time()))


def get_state(uid):
    r = q("SELECT * FROM state WHERE user_id=?", (uid,), one=True)
    if not r or not r["state"]:
        return None
    if time.time() - (r["ts"] or 0) > 6 * 3600:      # حالت‌های رهاشده بعد از ۶ ساعت پاک می‌شوند
        clear_state(uid)
        return None
    try:
        data = json.loads(r["data"] or "{}")
    except Exception:
        data = {}
    return {"state": r["state"], "data": data}


def clear_state(uid):
    q("DELETE FROM state WHERE user_id=?", (uid,))


# ---------------------------------------------------------------- کاربران
def upsert_user(u) -> bool:
    """True اگر کاربر تازه باشد."""
    row = q("SELECT 1 FROM users WHERE user_id=?", (u.id,), one=True)
    if row:
        q("UPDATE users SET username=?, first_name=?, last_seen=? WHERE user_id=?",
          (u.username or "", u.first_name or "", now_str(), u.id))
        return False
    with _lock:
        cur = conn.execute("INSERT OR IGNORE INTO users(user_id,username,first_name,created_at,last_seen) VALUES(?,?,?,?,?)",
                           (u.id, u.username or "", u.first_name or "", now_str(), now_str()))
        conn.commit()
    return cur.rowcount == 1


def is_banned(uid) -> bool:
    r = q("SELECT banned FROM users WHERE user_id=?", (uid,), one=True)
    return bool(r and r["banned"])


def log_event(uid, kind, node_id=0, file_id=0):
    try:
        q("INSERT INTO events(user_id,kind,node_id,file_id,day,created_at) VALUES(?,?,?,?,?,?)",
          (uid, kind, node_id, file_id, today_str(), now_str()))
    except Exception:
        pass


# ---------------------------------------------------------------- درخت پوشه‌ها
def node(nid):
    return q("SELECT * FROM nodes WHERE id=?", (nid,), one=True)


def children(parent_id, only_active=True):
    sql = "SELECT * FROM nodes WHERE parent_id=?" + (" AND active=1" if only_active else "") + " ORDER BY sort_order, id"
    return q(sql, (parent_id,), all_=True) or []


def files_in(node_id, only_active=True):
    sql = "SELECT * FROM files WHERE node_id=?" + (" AND active=1" if only_active else "") + " ORDER BY sort_order, id"
    return q(sql, (node_id,), all_=True) or []


def file_row(fid):
    return q("SELECT * FROM files WHERE id=?", (fid,), one=True)


def depth(nid) -> int:
    d, seen = 0, set()
    while nid and nid not in seen:
        seen.add(nid)
        r = node(nid)
        if not r:
            break
        d += 1
        nid = r["parent_id"]
    return d


def path_ids(nid):
    """از ریشه تا خود پوشه (لیست آیدی‌ها)"""
    out, seen = [], set()
    while nid and nid not in seen:
        seen.add(nid)
        r = node(nid)
        if not r:
            break
        out.append(r["id"])
        nid = r["parent_id"]
    return list(reversed(out))


def path_title(nid, sep=" ‹ ") -> str:
    ids = path_ids(nid)
    return sep.join(node(i)["title"] for i in ids) if ids else "صفحه اصلی"


def is_visible(nid) -> bool:
    """پوشه و تمام والدینش فعال باشند (پوشه‌ی حذف‌شده/یتیم هرگز نمایان نیست)"""
    if not nid:
        return True
    ids = path_ids(nid)
    if not ids or ids[-1] != nid:
        return False
    top = node(ids[0])
    if not top or top["parent_id"] != 0:       # زنجیره‌ی والدین وسطش بریده شده
        return False
    for i in ids:
        r = node(i)
        if not r or not r["active"]:
            return False
    return True


def descendants(nid):
    out, stack = [], [nid]
    while stack:
        cur = stack.pop()
        for c in children(cur, only_active=False):
            out.append(c["id"])
            stack.append(c["id"])
    return out


def add_node(parent_id, title, description=""):
    nxt = (q("SELECT COALESCE(MAX(sort_order),0)+1 AS n FROM nodes WHERE parent_id=?", (parent_id,), one=True)["n"])
    return q("INSERT INTO nodes(parent_id,title,description,sort_order,created_at) VALUES(?,?,?,?,?)",
             (parent_id, title, description, nxt, now_str()))


def delete_node(nid):
    ids = [nid] + descendants(nid)
    with _lock:
        for i in ids:
            conn.execute("DELETE FROM files WHERE node_id=?", (i,))
            conn.execute("DELETE FROM nodes WHERE id=?", (i,))
            conn.execute("DELETE FROM admins WHERE node_id=?", (i,))
        conn.commit()
    return len(ids)


def add_file(node_id, file_id, unique_id, kind, name, mime, size, uploader_id, caption=""):
    nxt = (q("SELECT COALESCE(MAX(sort_order),0)+1 AS n FROM files WHERE node_id=?", (node_id,), one=True)["n"])
    return q("INSERT INTO files(node_id,file_id,unique_id,kind,name,caption,mime,size,uploader_id,sort_order,created_at) "
             "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
             (node_id, file_id, unique_id, kind, name, caption, mime, size or 0, uploader_id, nxt, now_str()))


def order_files(pairs):
    """pairs: [[message_id, file_id]] — تردها نامرتب پردازش می‌کنند؛ ترتیب را طبق پیام‌ها می‌چیند."""
    with _lock:
        ids = [f for _, f in sorted(pairs)]
        rows = [file_row(i) for i in ids]
        ids = [r["id"] for r in rows if r]
        slots = sorted(r["sort_order"] for r in rows if r)
        for fid, slot in zip(ids, slots):
            conn.execute("UPDATE files SET sort_order=? WHERE id=?", (slot, fid))
        conn.commit()


def swap_order(table, rid, direction):
    """جابه‌جایی ترتیب با همسایه‌ی بالا/پایین (در یک پوشه‌ی مشترک)."""
    assert table in ("nodes", "files")
    col = "parent_id" if table == "nodes" else "node_id"
    r = q(f"SELECT * FROM {table} WHERE id=?", (rid,), one=True)
    if not r:
        return False
    sibs = q(f"SELECT id FROM {table} WHERE {col}=? ORDER BY sort_order, id", (r[col],), all_=True)
    ids = [s["id"] for s in sibs]
    i = ids.index(rid)
    j = i - 1 if direction == "u" else i + 1
    if j < 0 or j >= len(ids):
        return False
    ids[i], ids[j] = ids[j], ids[i]
    with _lock:
        for n, x in enumerate(ids, 1):
            conn.execute(f"UPDATE {table} SET sort_order=? WHERE id=?", (n, x))
        conn.commit()
    return True


def search(text, limit=20):
    term = norm(text).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{term}%"
    fl = _first_visible(
        "SELECT * FROM files WHERE active=1 AND (norm(name) LIKE ? ESCAPE '\\' OR norm_html(caption) LIKE ? ESCAPE '\\') "
        "ORDER BY downloads DESC, id DESC", (like, like), "node_id", limit)
    nl = _first_visible(
        "SELECT * FROM nodes WHERE active=1 AND norm(title) LIKE ? ESCAPE '\\' ORDER BY id DESC", (like,), "id", limit)
    return nl, fl


def _first_visible(sql, params, key, limit, batch=200):
    """به‌جای خواندن همه‌ی نتیجه‌ها (و چک مسیر برای هرکدام)، دسته‌دسته می‌خواند و با رسیدن به limit می‌ایستد."""
    out, off = [], 0
    while len(out) < limit:
        rows = q(sql + " LIMIT ? OFFSET ?", tuple(params) + (batch, off), all_=True) or []
        if not rows:
            break
        for r in rows:
            if is_visible(r[key]):
                out.append(r)
                if len(out) >= limit:
                    break
        off += batch
    return out


# ---------------------------------------------------------------- ادمین‌ها
def admin_scopes(uid):
    return [r["node_id"] for r in (q("SELECT node_id FROM admins WHERE user_id=?", (uid,), all_=True) or [])]


def add_admin(uid, node_id=0):
    q("INSERT OR IGNORE INTO admins(user_id,node_id,added_at) VALUES(?,?,?)", (uid, node_id, now_str()))


def remove_admin(uid):
    q("DELETE FROM admins WHERE user_id=?", (uid,))


def list_admins():
    return q("SELECT user_id, GROUP_CONCAT(node_id) AS scopes FROM admins GROUP BY user_id", all_=True) or []


# ---------------------------------------------------------------- کانال‌های اجباری
def active_channels():
    return q("SELECT * FROM channels WHERE active=1", all_=True) or []


def all_channels():
    return q("SELECT * FROM channels ORDER BY id", all_=True) or []


# ---------------------------------------------------------------- آمار
def stats():
    one = lambda sql, p=(): q(sql, p, one=True)[0]
    t = today_str()
    week = (datetime.now(TZ).timestamp() - 7 * 86400)
    week_day = datetime.fromtimestamp(week, TZ).strftime("%Y-%m-%d")
    return {
        "users": one("SELECT COUNT(*) FROM users"),
        "banned": one("SELECT COUNT(*) FROM users WHERE banned=1"),
        "new_today": one("SELECT COUNT(*) FROM users WHERE created_at LIKE ?", (t + "%",)),
        "active_7d": one("SELECT COUNT(*) FROM users WHERE substr(last_seen,1,10) >= ?", (week_day,)),
        "folders": one("SELECT COUNT(*) FROM nodes"),
        "files": one("SELECT COUNT(*) FROM files WHERE active=1"),
        "dl_total": one("SELECT COUNT(*) FROM events WHERE kind='download'"),
        "dl_today": one("SELECT COUNT(*) FROM events WHERE kind='download' AND day=?", (t,)),
        "searches": one("SELECT COUNT(*) FROM events WHERE kind='search'"),
        "top_files": q("SELECT name, downloads FROM files WHERE downloads>0 ORDER BY downloads DESC LIMIT 5", all_=True) or [],
        "top_nodes": q("SELECT n.title AS title, COUNT(*) AS c FROM events e JOIN nodes n ON n.id=e.node_id "
                       "WHERE e.kind='open' GROUP BY e.node_id ORDER BY c DESC LIMIT 5", all_=True) or [],
    }
