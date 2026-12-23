# -*- coding: utf-8 -*-
"""
بک‌آپ، بازیابی، ادغام و ریست «کتابخانه اپلودی هوشمند».

• بک‌آپ = یک فایل JSON فشرده (library_backup_*.json.gz) از کل داده‌ها.
• بک‌آپ خودکار در «گروه بک‌آپ» ارسال و پین می‌شود (فاصله‌ی زمانی را خریدار تنظیم می‌کند).
• هنگام روشن شدن: اگر دیتابیس خالی باشد (مثلاً دیسک پاک شده)، آخرین پیام پین‌شده‌ی گروه خوانده و بازیابی می‌شود.
• بازیابی دستی: «جایگزینی کامل» یا «ادغام» (بدون پاک کردن داده‌ی فعلی).
"""

import gzip
import io
import json
import os
import re
import threading
import time
from redact import redact
from datetime import datetime

from . import db
from jalali import jalali_datetime_str
from .core import bot, OWNER_IDS, esc, fa, log, subscription_line

TABLES = ["users", "admins", "nodes", "files", "settings", "channels", "events"]
PREFIX = "library_backup_"
SUFFIX = ".json.gz"
MIN_INTERVAL, MAX_INTERVAL = 5, 60 * 24 * 30
FORMAT_VERSION = 1
MAX_BACKUP_BYTES = 30 * 1024 * 1024        # سقف حجم فایل بک‌آپ
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024     # سقف حجم باز‌شده (ضد gzip-bomb)

status = "none"          # وضعیت بازیابی هنگام روشن شدن: none | ok | failed
_send_lock = threading.Lock()


# ------------------------------------------------------------------ تنظیمات
def chat_id():
    """گروه بک‌آپ؛ اگر در دیتابیس تنظیم شده همان (حتی خالی = حذف‌شده)، وگرنه متغیر محیطی."""
    if db.has("backup_chat_id"):
        raw = db.get("backup_chat_id").strip()
    else:
        raw = os.getenv("BACKUP_CHAT_ID", "").strip()
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def owner_chat():
    """پیوی مالک (وقتی گروه بک‌آپ تنظیم نشده یا کار نکند)."""
    return min(OWNER_IDS) if OWNER_IDS else None


def targets():
    """مقصدهای بک‌آپ به ترتیب اولویت: گروه (اگر تنظیم شده)، بعد پیوی مالک."""
    out = [c for c in (chat_id(), owner_chat()) if c]
    return list(dict.fromkeys(out))


def interval_min() -> int:
    try:
        v = int(db.get("backup_interval_min"))
    except Exception:
        v = 180
    if v <= 0:
        return 0
    return max(MIN_INTERVAL, min(MAX_INTERVAL, v))


def fmt_interval(m: int) -> str:
    if m <= 0:
        return "خاموش"
    if m % 1440 == 0:
        return f"هر {fa(m // 1440)} روز"
    if m % 60 == 0:
        return f"هر {fa(m // 60)} ساعت"
    return f"هر {fa(m)} دقیقه"


def parse_interval(text: str):
    """30m / 6h / 1d / off  (یا عدد خالی = دقیقه). None = نامعتبر"""
    t = (text or "").strip().lower().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    if t in ("off", "0", "خاموش", "no"):
        return 0
    m = re.fullmatch(r"(\d+)\s*(m|min|h|d|دقیقه|ساعت|روز)?", t)
    if not m:
        return None
    n = int(m.group(1))
    u = m.group(2) or "m"
    mins = n * (60 if u in ("h", "ساعت") else 1440 if u in ("d", "روز") else 1)
    return mins if MIN_INTERVAL <= mins <= MAX_INTERVAL else None


def is_due() -> bool:
    m = interval_min()
    if not m or not targets():
        return False
    try:
        last = float(db.get("last_backup_ts") or 0)
    except ValueError:
        last = 0
    return time.time() - last >= m * 60


# ------------------------------------------------------------------ خروجی / ورودی
def _cols(table):
    return [r["name"] for r in db.q(f"PRAGMA table_info({table})", all_=True)]


def snapshot() -> dict:
    data = {"version": FORMAT_VERSION, "product": "uploader", "exported_at": db.now_str(), "tables": {}}
    for t in TABLES:
        sql = f"SELECT * FROM {t}"
        if t == "events":
            sql += " ORDER BY id DESC LIMIT 50000"
        data["tables"][t] = [dict(r) for r in db.q(sql, all_=True)]
    return data


def export_bytes() -> bytes:
    raw = json.dumps(snapshot(), ensure_ascii=False).encode("utf-8")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
        gz.write(raw)
    return buf.getvalue()


def file_name() -> str:
    return f"{PREFIX}{datetime.now(db.TZ).strftime('%Y%m%d_%H%M%S')}{SUFFIX}"


def parse(blob: bytes) -> dict:
    try:
        if len(blob) > MAX_BACKUP_BYTES:
            raise ValueError("too big")
        if blob[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(blob)) as gz:
                raw = gz.read(MAX_UNZIPPED_BYTES + 1)
            if len(raw) > MAX_UNZIPPED_BYTES:
                raise ValueError("too big")
        else:
            raw = blob
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ValueError("فایل بک‌آپ معتبر نیست (باید فایل library_backup_*.json.gz همین ربات باشد).")
    if not isinstance(data, dict) or data.get("product") != "uploader" or "tables" not in data:
        raise ValueError("این فایل بک‌آپ «کتابخانه اپلودی هوشمند» نیست.")
    return data


def summary(data: dict) -> str:
    t = data["tables"]
    return (f"📅 زمان بک‌آپ: {esc(jalali_datetime_str(data.get('exported_at')) or '—')}\n"
            f"📁 پوشه‌ها: {fa(len(t.get('nodes', [])))} · 📄 فایل‌ها: {fa(len(t.get('files', [])))}\n"
            f"👥 کاربران: {fa(len(t.get('users', [])))} · 🛡 ادمین‌ها: {fa(len(t.get('admins', [])))} · "
            f"🔐 کانال‌ها: {fa(len(t.get('channels', [])))}")


def is_fresh() -> bool:
    n = lambda t: db.q(f"SELECT COUNT(*) FROM {t}", one=True)[0]
    return n("nodes") == 0 and n("files") == 0 and n("users") == 0


def has_content() -> bool:
    return bool(db.q("SELECT 1 FROM nodes UNION ALL SELECT 1 FROM files LIMIT 1", one=True))


def pinned_backup(cid) -> bool:
    try:
        doc = getattr(getattr(bot.get_chat(cid), "pinned_message", None), "document", None)
        return bool(doc and (doc.file_name or "").startswith(PREFIX))
    except Exception:
        return False


def _setting_ok(rec) -> bool:
    """کلید/مقدار تنظیمات واردشده از بک‌آپ باید امن باشد (بک‌آپ می‌تواند توسط خریدار جعل شود)."""
    k, v = rec.get("key"), rec.get("value")
    if not isinstance(k, str) or not k or len(k) > 100:
        return False
    v = "" if v is None else str(v)
    if "\x00" in v or len(v) > 4000:
        return False
    if k in ("backup_chat_id", "access_chat_id") and v.strip() and not re.fullmatch(r"-?\d{1,20}", v.strip()):
        return False
    if k in ("backup_interval_min", "backup_interval_minutes") and v.strip() and not re.fullmatch(r"\d{1,10}", v.strip()):
        return False
    return True


def _insert(table, rec, replace=False):
    cols = [c for c in _cols(table) if c in rec]
    if not cols:
        return None
    sql = f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    with db._lock:
        cur = db.conn.execute(sql, [rec[c] for c in cols])
        return cur.lastrowid


def restore(data: dict, mode: str) -> dict:
    """بازیابی اتمیک: اگر وسط کار خطا رخ دهد، داده‌ی فعلی دست‌نخورده می‌ماند."""
    global status
    with db._lock:
        try:
            out = _restore(data, mode)
            db.conn.commit()
        except Exception:
            db.conn.rollback()
            raise
    status = "ok"
    return out


def _restore(data: dict, mode: str) -> dict:
    """mode: replace (جایگزینی کامل با حفظ شناسه‌ها) | merge (ادغام؛ داده‌ی فعلی پاک نمی‌شود)"""
    t = data["tables"]
    out = {"nodes": 0, "files": 0, "users": 0, "admins": 0, "channels": 0, "settings": 0}
    keep_chat = db.get("backup_chat_id") if db.has("backup_chat_id") else None
    with db._lock:
        if mode == "replace":
            for tb in ("events", "files", "nodes", "admins", "channels", "users", "settings"):
                db.conn.execute(f"DELETE FROM {tb}")
            for tb in ("users", "admins", "nodes", "files", "channels", "events"):
                for rec in t.get(tb, []):
                    if _insert(tb, rec, replace=True) is not None:
                        out[tb] = out.get(tb, 0) + 1
            for rec in t.get("settings", []):
                if rec.get("key") in ("backup_pin_mid", "backup_pin_chat") or not _setting_ok(rec):
                    continue
                _insert("settings", rec, replace=True)
                out["settings"] += 1
            if keep_chat is not None:                     # بازیابی نباید گروه بک‌آپ فعلی را عوض کند
                db.conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('backup_chat_id',?)", (keep_chat,))
            db.conn.commit()
            return out
        # ---- merge
        idmap = {0: 0}
        pending = list(t.get("nodes", []))
        for _ in range(db.MAX_DEPTH + 2):
            nxt = []
            for n in pending:
                if n["parent_id"] not in idmap:
                    nxt.append(n)
                    continue
                parent = idmap[n["parent_id"]]
                ex = db.conn.execute("SELECT id FROM nodes WHERE parent_id=? AND title=?", (parent, n["title"])).fetchone()
                if ex:
                    idmap[n["id"]] = ex["id"]
                else:
                    rec = dict(n)
                    rec.pop("id", None)
                    rec["parent_id"] = parent
                    new_id = _insert("nodes", rec)
                    idmap[n["id"]] = new_id
                    out["nodes"] += 1
            pending = nxt
            if not pending:
                break
        for f in t.get("files", []):
            if f["node_id"] not in idmap:
                continue
            node_id = idmap[f["node_id"]]
            _col = "unique_id" if f.get("unique_id") else "file_id"      # بدون unique_id هم ادغام تکراری نسازد
            if f.get(_col) and db.conn.execute(
                    f"SELECT 1 FROM files WHERE node_id=? AND {_col}=?", (node_id, f[_col])).fetchone():
                continue
            rec = dict(f)
            rec.pop("id", None)
            rec["node_id"] = node_id
            _insert("files", rec)
            out["files"] += 1
        for u in t.get("users", []):
            before = db.conn.total_changes
            _insert("users", u)
            if db.conn.total_changes > before:
                out["users"] += 1
        for a in t.get("admins", []):
            if a["node_id"] in idmap:
                rec = dict(a)
                rec["node_id"] = idmap[a["node_id"]]
                before = db.conn.total_changes
                _insert("admins", rec)
                out["admins"] += db.conn.total_changes - before
        for c in t.get("channels", []):
            rec = dict(c)
            rec.pop("id", None)
            before = db.conn.total_changes
            _insert("channels", rec)
            out["channels"] += db.conn.total_changes - before
        for s in t.get("settings", []):
            if not _setting_ok(s) or s.get("key", "").startswith(("backup_", "last_backup")):
                continue
            if not db.conn.execute("SELECT 1 FROM settings WHERE key=?", (s["key"],)).fetchone():
                _insert("settings", s)
                out["settings"] += 1
        db.conn.commit()
    return out


def wipe_all():
    """ریست کامل (گروه بک‌آپ و زمان‌بندی حفظ می‌شود)."""
    keep = {k: db.get(k) for k in ("backup_chat_id", "backup_interval_min") if db.has(k)}
    with db._lock:
        with db.conn:        # یا همه با هم، یا هیچ‌کدام
            for tb in ("events", "files", "nodes", "admins", "channels", "users", "settings", "state"):
                db.conn.execute(f"DELETE FROM {tb}")
            for k, v in keep.items():
                db.conn.execute("INSERT INTO settings(key,value) VALUES(?,?)", (k, v))


# ------------------------------------------------------------------ ارسال به گروه
def _notify(text):
    for o in OWNER_IDS:
        try:
            bot.send_message(o, text)
        except Exception:
            pass


def caption() -> str:
    s = db.stats()
    sub = subscription_line()
    return (f"🔄 بک‌آپ کتابخانه — {jalali_datetime_str(db.now_str())}\n"
            f"📁 {fa(s['folders'])} پوشه · 📄 {fa(s['files'])} فایل · 👥 {fa(s['users'])} کاربر"
            + (f"\n{sub}" if sub else ""))


def _send_and_pin(cid, blob, name):
    """بک‌آپ را در چت می‌فرستد و پین می‌کند. اگر پین نشد False (ولی فایل ارسال شده)."""
    f = io.BytesIO(blob)
    f.name = name
    msg = bot.send_document(cid, f, visible_file_name=name, caption=caption(), disable_notification=True)
    old, old_chat = db.get("backup_pin_mid"), db.get("backup_pin_chat")
    try:
        bot.pin_chat_message(cid, msg.message_id, disable_notification=True)
    except Exception as e:
        where = "گروه" if cid != owner_chat() else "پیوی"
        _notify(f"⚠️ بک‌آپ در {where} ارسال شد ولی پین نشد.\n"
                + ("ربات باید در گروه ادمین باشد و دسترسی «Pin messages» داشته باشد.\n" if where == "گروه" else "")
                + f"{esc(redact(e))}")
        return False
    db.put("backup_pin_mid", msg.message_id)
    db.put("backup_pin_chat", cid)
    if old.isdigit() and int(old) != msg.message_id and old_chat in ("", str(cid)):
        try:
            bot.unpin_chat_message(cid, int(old))
        except Exception:
            pass
    return True


def _all_permanent(errors) -> bool:
    return all(_is_permanent(e) for e in errors)


def send_to_group(force=False) -> bool:
    """بک‌آپ را در گروه بک‌آپ (اگر هست) و در غیر این صورت در پیوی مالک می‌فرستد و پین می‌کند.
    True یعنی در یکی از مقصدها ارسال شد."""
    with _send_lock:
        try:
            db.put("last_backup_ts", int(time.time()))
        except Exception:
            pass
        blob = export_bytes()
        name = file_name()
        sent = False
        errors = []
        for cid in targets():
            if not has_content() and pinned_backup(cid):
                _notify("⚠️ کتابخانه خالی است ولی یک بک‌آپ پین‌شده وجود دارد؛ برای حفظ آن، بک‌آپ جدید ارسال نشد.\n"
                        "از «💾 بک‌آپ و بازیابی» فایل پین‌شده را بازیابی کن.")
                return False
            if status == "failed":
                _notify("⚠️ چون خواندن بک‌آپ پین‌شده هنگام روشن شدن ناموفق بود، بک‌آپ جدید پین نمی‌شود "
                        "(تا بک‌آپ سالم با داده‌ی ناقص جایگزین نشود). از «بازیابی دستی» استفاده کن.")
                break
            try:
                _send_and_pin(cid, blob, name)
                sent = True
                break
            except Exception as e:
                errors.append(f"{'پیوی' if cid == owner_chat() else 'گروه'}: {redact(e)}")
        if errors and not sent and not _all_permanent(errors):
            _notify("⚠️ ارسال بک‌آپ ناموفق بود:\n" + esc("\n".join(errors)))
        if not sent:                      # آخرین راه: فایل را بدون پین برای مالک‌ها بفرست
            for o in OWNER_IDS:
                try:
                    f = io.BytesIO(blob)
                    f.name = name
                    bot.send_document(o, f, visible_file_name=name, caption=caption())
                except Exception:
                    pass
        db.put("last_backup_time", db.now_str())
        return sent


# ------------------------------------------------------------------ بازیابی هنگام روشن شدن
def _restore_from_pin(cid, force, fresh):
    """True = بازیابی شد، None = پینِ بک‌آپ در این چت نبود. خطا raise می‌شود."""
    chat = bot.get_chat(cid)
    pm = getattr(chat, "pinned_message", None)
    doc = getattr(pm, "document", None) if pm else None
    name = (getattr(doc, "file_name", "") or "").lower()
    if not doc or not (name.startswith(PREFIX) and name.endswith(SUFFIX)):
        return None
    me = bot.get_me().id
    if not pm.from_user or pm.from_user.id != me:
        log.warning("آخرین پین توسط خود ربات ارسال نشده؛ نادیده گرفته شد.")
        return None
    if (getattr(doc, "file_size", 0) or 0) > MAX_BACKUP_BYTES:
        raise ValueError("فایل بک‌آپ پین‌شده بیش از حد بزرگ است.")
    data = parse(bot.download_file(bot.get_file(doc.file_id).file_path))
    mode = "replace" if (fresh or force == "replace") else "merge"
    res = restore(data, mode)
    db.put("backup_pin_mid", pm.message_id)
    db.put("backup_pin_chat", cid)
    log.info("بازیابی از پین انجام شد (%s): %s", mode, res)
    _notify(f"✅ ربات روشن شد و اطلاعات از بک‌آپ پین‌شده بازیابی شد ({'جایگزینی' if mode == 'replace' else 'ادغام'}).\n{summary(data)}")
    return True


_PERMANENT = ("chat not found", "forbidden", "bot was kicked", "bot is not a member", "user is deactivated",
              "peer_id_invalid", "have no rights", "not enough rights", "group chat was upgraded")


def _is_permanent(e) -> bool:
    """خطای «دائمی» یعنی این چت برای ربات در دسترس نیست (مثلاً مالک هنوز /start نزده یا ربات به گروه اضافه نشده).
    چنین خطایی برای ربات تازه‌ساخته عادی است و نباید کاربر را بترساند."""
    t = str(e).lower()
    return any(x in t for x in _PERMANENT)


def startup_restore() -> str:
    global status
    force = os.getenv("FORCE_RESTORE", "").strip().lower()          # merge | replace (از ربات‌ساز)
    fresh = is_fresh()
    cands = targets()
    if not cands or (not fresh and force not in ("merge", "replace")):
        status = "none"
        return status
    last = None
    for cid in cands:                      # اول گروه، بعد پیوی مالک
        for _ in range(3):
            try:
                if _restore_from_pin(cid, force, fresh):
                    status = "ok"
                    return status
                break                      # پینی در این چت نیست؛ چت بعدی
            except Exception as e:
                last = e
                if _is_permanent(e):       # چت در دسترس نیست؛ بی‌صدا برو سراغ مقصد بعدی
                    log.info("بک‌آپ پین‌شده در %s قابل خواندن نیست (%s)؛ رد شد.", cid, e)
                    last = None
                    break
                time.sleep(3)
        else:
            status = "failed"
            log.error("بازیابی از پین ناموفق (%s): %s", cid, last)
            _notify(f"⚠️ خواندن بک‌آپ پین‌شده ناموفق بود:\n{esc(last)}\n\n"
                    "تا رفع مشکل، بک‌آپ جدید پین نمی‌شود. می‌توانی فایل بک‌آپ را از «💾 بک‌آپ و بازیابی» دستی بازیابی کنی.")
            return status
    log.info("پیام بک‌آپ پین‌شده پیدا نشد؛ بدون بازیابی ادامه می‌دهیم.")
    status = "none"
    return status


def scheduler_loop():
    while True:
        try:
            if is_due():
                send_to_group()
        except Exception as e:
            log.error("backup scheduler: %s", e)
        time.sleep(30)


def start_scheduler():
    threading.Thread(target=scheduler_loop, daemon=True).start()
