# -*- coding: utf-8 -*-
"""
«🏟 لیگ مسابقه»: کاربر VIP در کانال/گروه خودش مسابقه برگزار می‌کند (فقط ربات مادر).

تنظیمات در چت خصوصی (درس، مبحث، سختی، تعداد، زمان، مقصد) ← ربات پیام ثبت‌نام را در مقصد
منتشر می‌کند ← میزبان شروع/توقف/لغو می‌کند. منطق مسابقه در league_engine.py است.
"""
import json
import random
import threading
import time

from telebot import types

import bot_core as core
import coins
from exam_center.catalog import CHAPTER_TITLES, COURSES, KONKUR_BASE, track_for
from league_engine import SQUARES, Engine, RetryLater, esc, fa

BTN_PICK_CHANNEL = "📢 انتخاب کانال"
BTN_PICK_GROUP = "👥 انتخاب گروه"
BTN_PICK_BACK = "↩️ برگشت به لیگ"
REQ_CHANNEL, REQ_GROUP = 76001, 76002

DIFFS = {0: "ترکیبی", 1: "آسان", 2: "متوسط", 3: "سخت"}
COUNTS = (5, 10, 15, 20, 30)
MAX_COUNT = 30
SECONDS = (15, 20, 30, 45, 60, 90)
PAGE = 8
PRIZES = ([], [30, 20, 10], [60, 40, 20], [150, 100, 50])
TEAM_NAME_MAX = 20
BOTS = (0, 2, 4, 6, 10)

_drafts = {}            # uid -> تنظیمات نیمه‌کاره
_naming = set()         # کسانی که باید اسم دو تیم را بفرستند
_username = ""
_engine = None
_bot = None


# ---------- دیتابیس ----------
def init_tables():
    core.db_exec("""CREATE TABLE IF NOT EXISTS leagues (
        id INTEGER PRIMARY KEY AUTOINCREMENT, host_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
        phase TEXT NOT NULL, data TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT '')""")
    core.db_exec("""CREATE TABLE IF NOT EXISTS league_chats (
        host_id INTEGER NOT NULL, chat_id INTEGER NOT NULL, title TEXT DEFAULT '', used_at TEXT DEFAULT '',
        PRIMARY KEY (host_id, chat_id))""")


def _save(lid, host, chat_id, phase, data):
    core.db_exec("UPDATE leagues SET host_id=?, chat_id=?, phase=?, data=? WHERE id=?",
                 (host, chat_id, phase, data, lid))


def _new_id(uid, chat_id) -> int:
    with core.db_lock:
        cur = core.conn.execute("INSERT INTO leagues (host_id, chat_id, phase, created_at) VALUES (?,?,?,?)",
                                (uid, chat_id, "new", core.dt_str()))
        core.conn.commit()
        return cur.lastrowid


# ---------- جایزه (سکه‌ی خود میزبان) ----------
def _move_coins(uid: int, delta: int, ref: str, kind: str = "league"):
    """داخل core.db_lock صدا زده شود."""
    core.conn.execute("INSERT OR IGNORE INTO exam_user_stats (user_id) VALUES (?)", (uid,))
    core.conn.execute("UPDATE exam_user_stats SET coins=coins+? WHERE user_id=?", (delta, uid))
    coins.log(core.conn, uid, delta, kind, ref)


def _short_text(total: int, fee: int) -> str:
    parts = ([f"راه‌اندازی {fa(fee)}"] if fee else []) + ([f"جایزه {fa(total)}"] if total else [])
    return f"سکه‌ی کافی نداری؛ {fa(total + fee)} سکه لازم است ({' + '.join(parts)})."


def escrow(lid: int, host: int, total: int, fee: int = 0) -> str:
    """موقع شروع، هزینه‌ی راه‌اندازی و سکه‌ی جایزه یک‌جا از حساب میزبان برداشته می‌شود."""
    with core.db_lock:
        row = core.conn.execute("SELECT coins FROM exam_user_stats WHERE user_id=?", (host,)).fetchone()
        if not row or row[0] < total + fee:
            return _short_text(total, fee)
        try:
            if fee:
                _move_coins(host, -fee, f"league:{lid}", "league_fee")
            if total:
                _move_coins(host, -total, f"league:{lid}")
            core.conn.commit()
        except Exception:
            core.conn.rollback()
            raise
    return ""


def settle(lid: int, pays: list):
    """واریز جایزه‌ها و برگشت باقی‌مانده، همه یا هیچ."""
    with core.db_lock:
        try:
            for uid, amount in pays:
                _move_coins(uid, amount, f"league:{lid}")
            core.conn.commit()
        except Exception:
            core.conn.rollback()
            raise


def review_url(lid: int) -> str:
    return f"https://t.me/{_username}?start=lgr_{lid}" if _username else ""


# ---------- مرور خصوصی ----------
def review_messages(lid: int, uid: int) -> list:
    row = core.db_exec("SELECT phase, data FROM leagues WHERE id=?", (lid,), fetchone=True)
    if not row:
        return ["این مسابقه پیدا نشد."]
    if row["phase"] != "done":
        return ["مرور بعد از تمام شدن مسابقه باز می‌شود."]
    d = json.loads(row["data"])
    player = d["players"].get(str(uid))
    if not player:
        return ["تو در این مسابقه شرکت نکرده‌ای."]
    blocks = []
    for i, q in enumerate(d["qs"][:d["closed"]]):
        mine = player["a"].get(str(i))
        if mine and mine[0]:
            continue
        yours = esc(q["options"][mine[2]]) if mine and len(mine) > 2 else "بی‌پاسخ"
        block = (f"❓ <b>سؤال {fa(i + 1)}</b>\n{esc(q['text'])}\n\n"
                 f"🤍 جواب تو: {yours}\n✅ درست: {esc(q['options'][q['correct']])}")
        if q.get("explanation"):
            block += f"\n💡 {esc(q['explanation'][:700])}"
        blocks.append(block)
    if not blocks:
        return ["🎉 همه‌ی سؤال‌ها را درست جواب دادی؛ چیزی برای مرور نیست."]
    out = [f"📚 <b>مرور غلط‌ها</b> ({fa(len(blocks))} سؤال)"]
    for block in blocks:
        if len(out[-1].encode("utf-16-le")) + len(block.encode("utf-16-le")) > 7600:
            out.append(block)
        else:
            out[-1] += "\n\n" + block
    return out


# ---------- دسترسی ----------
def can_host(uid: int) -> bool:
    """فقط اشتراک VIP فعال (با هر مدتی)، کاربران مجازِ دائمی و ادمین‌ها. دوره‌ی رایگان/هدیه نه."""
    return core.access_kind(uid) in ("admin", "legacy", "vip")


def _no_access_text() -> str:
    return ("🏟 <b>لیگ مسابقه</b>\n\nبرگزاری مسابقه مخصوص اعضای 💎 <b>VIP</b> است.\n"
            f"برای عضویت ویژه به {esc(core.SUPPORT_USERNAME)} پیام بده.")


# ---------- سکه‌ی اعضای VIP ----------
def vip_ids() -> set:
    """همه‌ی کسانی که الان VIP هستند: اشتراک فعال، مجازِ دائمی و ادمین‌ها."""
    rows = core.db_exec("SELECT user_id FROM allowed_users UNION SELECT user_id FROM memberships "
                        "WHERE status='vip' AND (COALESCE(vip_until,'')='' OR vip_until>?)",
                        (core.dt_str(),), fetchall=True) or []
    import staff
    return {r["user_id"] for r in rows} | set(core.ADMIN_IDS) | set(staff.all_admins())


def grant_vip_coins():
    """VIPهای قبلی و تازه؛ هنگام بالا آمدن و بعد هر دقیقه صدا زده می‌شود."""
    try:
        if coins.grant_vip(core.conn, core.db_lock, vip_ids()):
            threading.Thread(target=core.send_auto_backup, daemon=True).start()
    except Exception as e:
        print(f"[league] vip coins: {e!r}")


# ---------- سؤال‌ها ----------
def _filters(cfg: dict):
    sql = ("FROM questions q WHERE q.is_active=1 "
           "AND q.id NOT IN (SELECT question_id FROM deleted_questions) "
           # سؤال‌های «آزمون جامع» لو نرود
           "AND q.id NOT IN (SELECT x.question_id FROM exam_questions x JOIN exams e ON e.id=x.exam_id WHERE e.is_active=1) "
           "AND q.chapter_no!=99 "
           "AND NOT EXISTS (SELECT 1 FROM exam_settings s WHERE s.key='hide_ch:' || q.chapter_no AND s.value='1') ")
    params = []
    sql += "AND q.chapter_no>=? " if cfg["konkur"] else "AND q.chapter_no<? "
    params.append(KONKUR_BASE)
    if cfg.get("chapter") is not None:
        sql += "AND q.chapter_no=? "
        params.append(cfg["chapter"])
    elif cfg.get("subject"):
        course = _course(cfg["subject"])
        nos = [c["no"] for u in course["units"] for c in u["chapters"]] if course else []
        sql += f"AND q.chapter_no IN ({','.join('?' * len(nos)) or 'NULL'}) "
        params += nos
    if cfg.get("diff"):
        sql += "AND q.difficulty=? "
        params.append(cfg["diff"])
    return sql, tuple(params)


def pool_size(cfg: dict) -> int:
    sql, params = _filters(cfg)
    return core.db_exec("SELECT COUNT(*) AS c " + sql, params, fetchone=True)["c"]


def pick_questions(cfg: dict) -> list:
    sql, params = _filters(cfg)
    rows = core.db_exec("SELECT q.text, q.option_1, q.option_2, q.option_3, q.option_4, q.correct_index, "
                        "q.explanation " + sql + "ORDER BY RANDOM() LIMIT ?",
                        params + (cfg["count"],), fetchall=True) or []
    out = []
    for r in rows:
        order = random.sample(range(4), 4)
        opts = [r["option_1"], r["option_2"], r["option_3"], r["option_4"]]
        out.append({"text": r["text"], "options": [opts[k] for k in order],
                    "correct": order.index(r["correct_index"]), "explanation": r["explanation"] or ""})
    return out


def _course(subject: str):
    return next((c for c in COURSES if c["subject"] == subject), None)


def _chapter_counts(cfg: dict) -> dict:
    base = dict(cfg, subject=None, chapter=None)
    sql, params = _filters(base)
    rows = core.db_exec("SELECT q.chapter_no AS no, COUNT(*) AS c " + sql + "GROUP BY q.chapter_no",
                        params, fetchall=True) or []
    return {r["no"]: r["c"] for r in rows}


def _labels(cfg: dict) -> dict:
    course = _course(cfg.get("subject") or "")
    chapter = cfg.get("chapter")
    return dict(cfg,
                subject_name=course["name"] if course else
                ("تصادفی از دروس کنکور" if cfg["konkur"] else "تصادفی از همه‌ی درس‌ها"),
                chapter_name="تصادفی" if chapter is None else CHAPTER_TITLES.get(chapter, f"فصل {fa(chapter)}"),
                diff_name=DIFFS[cfg.get("diff") or 0])


# ---------- تلگرام ----------
def _button(text, data):
    if data.startswith("https://"):
        return types.InlineKeyboardButton(text, url=data)
    return types.InlineKeyboardButton(text, callback_data=data)


def _kb(rows):
    kb = types.InlineKeyboardMarkup()
    for row in rows:
        kb.row(*[_button(t, d) for t, d in row])
    return kb


def _retry_after(e):
    try:
        if e.error_code == 429:
            return int(e.result_json["parameters"]["retry_after"]) + 1
    except Exception:
        pass
    return None


class Transport:
    def __init__(self, bot):
        self.bot = bot

    def _call(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:
            wait = _retry_after(e)
            if wait:
                raise RetryLater(wait)
            if "message is not modified" in str(e):
                return None
            raise

    def send(self, chat_id, text, rows):
        msg = self._call(self.bot.send_message, chat_id, text, parse_mode="HTML",
                         reply_markup=_kb(rows) if rows else None)
        return msg.message_id

    def edit(self, chat_id, message_id, text, rows):
        self._call(self.bot.edit_message_text, text, chat_id, message_id, parse_mode="HTML",
                   reply_markup=_kb(rows) if rows else None)

    def notify(self, user_id, text):
        self._call(self.bot.send_message, user_id, text, parse_mode="HTML")


# ---------- صفحه‌های تنظیم ----------
def _draft(uid: int) -> dict:
    d = _drafts.get(uid)
    if d is None:
        try:
            konkur = track_for(core.get_education(uid)) == "konkur"
        except Exception:
            konkur = False
        d = _drafts[uid] = {"konkur": konkur, "subject": None, "chapter": None, "diff": 0,
                            "count": 10, "secs": 30, "chat_id": None, "chat_title": "",
                            "teams": None, "prizes": [], "bots": 0}
    return d


def _prize_label(prizes) -> str:
    return "، ".join(fa(x) for x in prizes) + " سکه" if prizes else "بدون جایزه"


def panel(uid: int):
    d = _draft(uid)
    v = _labels(d)
    dest = d["chat_title"] or "انتخاب نشده"
    text = ("🏟 <b>لیگ مسابقه‌ی جدید</b>\n\n"
            f"مسیر: {'🎯 کنکور' if d['konkur'] else '🩺 دانشگاهی'}\n"
            f"📘 درس: <b>{esc(v['subject_name'])}</b>\n"
            f"📑 مبحث: <b>{esc(v['chapter_name'])}</b>\n"
            f"🎚 سختی: <b>{v['diff_name']}</b>\n"
            f"❓ تعداد سؤال: <b>{fa(d['count'])}</b> (موجود: {fa(pool_size(d))})\n"
            f"⏱ زمان هر سؤال: <b>{fa(d['secs'])} ثانیه</b>\n"
            f"👥 حالت: <b>{esc(' ⚔️ '.join(d['teams'])) if d['teams'] else 'فردی'}</b>\n"
            f"🎁 جایزه: <b>{_prize_label(d['prizes'])}</b>\n"
            f"🤖 AI‌های رقیب: <b>{'در حالت تیمی ندارد' if d['teams'] else fa(d['bots'])}</b>\n"
            f"📍 مقصد: <b>{esc(dest)}</b>\n\n"
            f"🪙 هزینه‌ی راه‌اندازی: <b>{fa(coins.league_fee(core.conn, core.db_lock))} سکه</b> "
            f"(موجودی تو: {fa(coins.balance(core.conn, core.db_lock, uid))})\n"
            "<i>موقع «شروع مسابقه» کم می‌شود؛ اگر قبل از تمام شدن سؤال اول لغو کنی برمی‌گردد.</i>")
    rows = [[("🩺/🎯 تغییر مسیر", "lg:track")],
            [("📘 درس", "lg:subs:0"), ("📑 مبحث", "lg:chs:0")],
            [("🎚 سختی", "lg:diffs"), ("⏱ زمان", "lg:secs")],
            [("❓ تعداد سؤال", "lg:counts")],
            [("👥 فردی / تیمی", "lg:mode"), ("🎁 جایزه", "lg:prizes")],
            [("🤖 AI‌های رقیب", "lg:bots")],
            [("📍 مقصد پیام", "lg:dest")],
            [("🚀 انتشار پیام ثبت‌نام", "lg:publish")]]
    return text, rows


def control(lg):
    d = lg.d
    phase = d["phase"]
    names = {"reg": "در حال ثبت‌نام", "asking": "در حال اجرا", "gap": "در حال اجرا", "paused": "متوقف"}
    real = sum(1 for uid in d["players"] if int(uid) > 0)
    now = "" if phase == "reg" else f"\n❓ سؤال {fa(d['i'] + 1)} از {fa(len(d['qs']))}"
    text = (f"🎛 <b>کنترل مسابقه</b>\n\nوضعیت: <b>{names.get(phase, 'تمام‌شده')}</b>\n"
            f"👥 شرکت‌کننده‌ها: <b>{fa(real)}</b>"
            + (f" (+ {fa(len(d['players']) - real)} 🤖)" if len(d["players"]) > real else "") + now)
    rows = []
    if phase == "reg":
        rows.append([("▶️ شروع مسابقه", f"lg:go:{lg.id}")])
    elif phase == "paused":
        rows.append([("▶️ ادامه", f"lg:resume:{lg.id}")])
    elif phase in ("asking", "gap"):
        if d["pause_after"]:
            rows.append([("▶️ لغو توقف", f"lg:resume:{lg.id}")])
        else:
            rows.append([("⏸ توقف", f"lg:pause:{lg.id}"), ("⏭ بستن سؤال", f"lg:skip:{lg.id}")])
    if phase != "reg":
        rows.append([("⏹ پایان و اعلام نتیجه", f"lg:end:{lg.id}")])
    rows.append([("❌ لغو مسابقه", f"lg:ask_cancel:{lg.id}"), ("🔄 تازه‌سازی", f"lg:ctl:{lg.id}")])
    return text, rows


def open_home(chat_id: int, uid: int):
    lg = _engine.of_host(uid)
    if lg:
        text, rows = control(lg)          # مسابقه‌ی باز حتی با تمام شدن VIP قابل مدیریت می‌ماند
    elif not can_host(uid):
        _bot.send_message(chat_id, _no_access_text(), parse_mode="HTML")
        return
    else:
        text, rows = panel(uid)
    _bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=_kb(rows))


def set_destination(uid: int, chat_id: int) -> str:
    """مقصد فقط وقتی پذیرفته می‌شود که هم ربات و هم خود میزبان آنجا دسترسی لازم داشته باشند."""
    try:
        chat = _bot.get_chat(chat_id)
        me = _bot.get_chat_member(chat.id, _bot.get_me().id)
        user = _bot.get_chat_member(chat.id, uid)
    except Exception as e:
        print(f"[league] destination {chat_id}: {e!r}")
        return "❌ به این گفتگو دسترسی ندارم. اول ربات را در آن ادمین کن و دوباره انتخابش کن."
    if user.status not in ("creator", "administrator"):
        return "❌ فقط در کانال یا گروهی که خودت ادمینش هستی می‌توانی مسابقه بگذاری."
    if chat.type == "channel":
        if me.status != "administrator" or not getattr(me, "can_post_messages", False):
            return "❌ ربات باید ادمین کانال با دسترسی «ارسال پیام» باشد."
    elif chat.type in ("group", "supergroup"):
        if me.status not in ("administrator", "member"):
            return "❌ ربات عضو این گروه نیست."
    else:
        return "❌ مقصد باید کانال یا گروه باشد."
    d = _draft(uid)
    d["chat_id"], d["chat_title"] = chat.id, chat.title or str(chat.id)
    core.db_exec("INSERT OR REPLACE INTO league_chats (host_id, chat_id, title, used_at) VALUES (?,?,?,?)",
                 (uid, chat.id, d["chat_title"], core.dt_str()))
    return f"✅ مقصد: {esc(d['chat_title'])}"


def publish(uid: int, host_name: str) -> str:
    """'' یعنی موفق؛ در غیر این صورت متن خطا."""
    if not can_host(uid):
        return "برگزاری مسابقه مخصوص اعضای VIP است."
    if _engine.of_host(uid):
        return "یک مسابقه‌ی باز داری؛ اول آن را تمام یا لغو کن."
    d = _draft(uid)
    if not d["chat_id"]:
        return "اول «📍 مقصد پیام» را انتخاب کن."
    total = sum(d["prizes"])
    fee = coins.league_fee(core.conn, core.db_lock)
    if coins.balance(core.conn, core.db_lock, uid) < total + fee:
        return _short_text(total, fee)
    if _engine.of_chat(d["chat_id"]):
        return "در این کانال/گروه همین الان یک مسابقه باز است."
    check = set_destination(uid, d["chat_id"])      # دسترسی‌ها ممکن است عوض شده باشد
    if check.startswith("❌"):
        return check[2:]
    questions = pick_questions(d)
    if not questions:
        return "برای این انتخاب سؤالی نیست؛ درس/مبحث/سختی را عوض کن."
    lid = _new_id(uid, d["chat_id"])
    name = core.get_nickname(uid) or host_name
    try:
        _engine.create(lid, uid, name, d["chat_id"], dict(_labels(d), fee=fee), questions)
    except Exception as e:
        print(f"[league] publish: {e!r}")
        core.db_exec("DELETE FROM leagues WHERE id=?", (lid,))
        return "ارسال پیام به مقصد ناموفق بود؛ دسترسی ربات را بررسی کن."
    _drafts.pop(uid, None)
    return ""


def _full_name(u) -> str:
    return " ".join(x for x in (u.first_name, getattr(u, "last_name", None)) if x) or "بدون‌نام"


# ---------- دکمه‌ها ----------
def _public_callback(call, parts):
    """دکمه‌های داخل کانال/گروه: ثبت‌نام و پاسخ؛ برای همه باز است."""
    uid = call.from_user.id
    lg = _engine.get(int(parts[2]))
    if not lg or lg.d["chat_id"] != call.message.chat.id:
        _bot.answer_callback_query(call.id, "این مسابقه تمام شده است.", show_alert=True)
        return
    if parts[1] == "j":
        text = _engine.join(lg.id, uid, _full_name(call.from_user))
    elif parts[1] == "t":
        text = _engine.join(lg.id, uid, _full_name(call.from_user), team=int(parts[3]))
    else:
        text = _engine.answer(lg.id, uid, _full_name(call.from_user), int(parts[3]), int(parts[4]))
    _bot.answer_callback_query(call.id, text)


def _show(call, text, rows):
    try:
        _bot.edit_message_text(text, call.message.chat.id, call.message.message_id,
                               parse_mode="HTML", reply_markup=_kb(rows))
    except Exception as e:
        if "message is not modified" not in str(e):
            print(f"[league] panel edit: {e!r}")


def _choice_rows(items, back="lg:panel", width=2):
    rows = [items[i:i + width] for i in range(0, len(items), width)]
    return rows + [[("↩️ بازگشت", back)]]


def _paged(items, page, prefix):
    page = max(0, min(page, (len(items) - 1) // PAGE if items else 0))
    rows = _choice_rows(items[page * PAGE:(page + 1) * PAGE])
    nav = []
    if page:
        nav.append(("◀️ قبلی", f"{prefix}:{page - 1}"))
    if (page + 1) * PAGE < len(items):
        nav.append(("بعدی ▶️", f"{prefix}:{page + 1}"))
    if nav:
        rows.insert(-1, nav)
    return rows


def _host_callback(call, parts):
    uid, action = call.from_user.id, parts[1]
    arg = parts[2] if len(parts) > 2 else ""

    # ----- کنترل مسابقه‌ی باز -----
    controls = {"go": _engine.start, "pause": _engine.pause, "resume": _engine.resume,
                "skip": _engine.skip, "end": _engine.finish, "cancel": _engine.cancel}
    if action in controls or action in ("ctl", "ask_cancel"):
        lg = _engine.get(int(arg))
        if not lg or lg.d["host"] != uid:
            _bot.answer_callback_query(call.id, "این مسابقه دیگر فعال نیست.", show_alert=True)
            return
        if action == "ask_cancel":
            _bot.answer_callback_query(call.id)
            _show(call, "❌ مسابقه لغو شود؟ امتیازها اعلام نمی‌شوند.",
                  [[("بله، لغو کن", f"lg:cancel:{lg.id}")], [("نه، برگرد", f"lg:ctl:{lg.id}")]])
            return
        note = controls[action](lg.id, uid) if action in controls else ""
        _bot.answer_callback_query(call.id, note or None)
        _show(call, *control(lg))
        return

    # ----- تنظیمات -----
    if not can_host(uid):
        _bot.answer_callback_query(call.id, "برگزاری مسابقه مخصوص اعضای VIP است.", show_alert=True)
        return
    d = _draft(uid)
    view = None
    _naming.discard(uid)
    if action == "mode":
        view = ("👥 مسابقه فردی باشد یا تیمی؟\n\nدر حالت تیمی، امتیاز تیم = جمع امتیاز برترین‌ها، "
                "به تعداد اعضای تیم کوچک‌تر.",
                [[("👤 فردی", "lg:solo"), ("👥 تیمی", "lg:team")], [("✏️ اسم تیم‌ها", "lg:names")],
                 [("↩️ بازگشت", "lg:panel")]])
    elif action == "solo":
        d["teams"] = None
    elif action == "team":
        d["teams"] = d["teams"] or ["تیم آبی", "تیم سبز"]
    elif action == "names":
        _naming.add(uid)
        view = ("✏️ اسم دو تیم را در دو خط بفرست. مثلاً:\n\nپزشکی ۱۴۰۲\nپزشکی ۱۴۰۳",
                [[("↩️ بازگشت", "lg:panel")]])
    elif action == "bots":
        view = ("🤖 چند تا از AI‌های رقیب (سطح متوسط) در مسابقه باشد؟\n\nبا علامت 🤖 در جدول می‌آیند، "
                "جدا شمرده می‌شوند و جایزه و مدال نمی‌گیرند.",
                _choice_rows([(fa(n), f"lg:bot:{n}") for n in BOTS], width=5))
    elif action == "bot" and int(arg) in BOTS:
        d["bots"] = int(arg)
    elif action == "prizes":
        have = coins.balance(core.conn, core.db_lock, uid)
        rows = [[(_prize_label(p), f"lg:prize:{k}")] for k, p in enumerate(PRIZES)]
        view = (f"🎁 جایزه‌ی نفر اول تا سوم از سکه‌ی <b>خودت</b> داده می‌شود (موجودی: {fa(have)}).\n"
                "موقع شروع کنار گذاشته می‌شود و اگر لغو شود یا برنده‌ای نباشد برمی‌گردد.",
                rows + [[("↩️ بازگشت", "lg:panel")]])
    elif action == "prize" and int(arg) < len(PRIZES):
        d["prizes"] = list(PRIZES[int(arg)])
    elif action == "track":
        d.update(konkur=not d["konkur"], subject=None, chapter=None)
    elif action == "subs":
        counts = _chapter_counts(d)
        items = [(f"{c['name']}", f"lg:sub:{c['subject']}") for c in COURSES
                 if (c["offset"] >= KONKUR_BASE) == d["konkur"]
                 and any(counts.get(ch["no"]) for u in c["units"] for ch in u["chapters"])]
        rows = [[("🎲 تصادفی (همه‌ی درس‌ها)", "lg:sub:-")]] + _paged(items, int(arg), "lg:subs")
        view = ("📘 درس را انتخاب کن:", rows)
    elif action == "sub":
        d.update(subject=None if arg == "-" else arg, chapter=None)
    elif action == "chs":
        course = _course(d["subject"] or "")
        if not course:
            _bot.answer_callback_query(call.id, "برای انتخاب مبحث اول یک درس مشخص انتخاب کن.", show_alert=True)
            return
        counts = _chapter_counts(d)
        items = [(f"{ch['title'][:28]} ({fa(counts[ch['no']])})", f"lg:ch:{ch['no']}")
                 for u in course["units"] for ch in u["chapters"] if counts.get(ch["no"])]
        rows = [[("🎲 تصادفی (همه‌ی مبحث‌ها)", "lg:ch:-")]] + _paged(items, int(arg), "lg:chs")
        view = ("📑 مبحث را انتخاب کن (عدد = تعداد سؤال):", rows)
    elif action == "ch":
        d["chapter"] = None if arg == "-" else int(arg)
    elif action == "diffs":
        view = ("🎚 درجه‌ی سختی:", _choice_rows([(n, f"lg:diff:{k}") for k, n in DIFFS.items()]))
    elif action == "diff" and int(arg) in DIFFS:
        d["diff"] = int(arg)
    elif action == "counts":
        view = (f"❓ تعداد سؤال (الان {fa(d['count'])}):",
                [[(fa(n), f"lg:count:{n}") for n in COUNTS],
                 [("➖", "lg:step:-1"), ("➕", "lg:step:1")],
                 [("↩️ بازگشت", "lg:panel")]])
    elif action in ("count", "step"):
        n = int(arg) if action == "count" else d["count"] + int(arg)
        d["count"] = max(1, min(MAX_COUNT, n))
        if action == "step":
            view = (f"❓ تعداد سؤال (الان {fa(d['count'])}):",
                    [[("➖", "lg:step:-1"), ("➕", "lg:step:1")], [("✅ تأیید", "lg:panel")]])
    elif action == "secs":
        view = ("⏱ زمان هر سؤال:", _choice_rows([(f"{fa(s)} ثانیه", f"lg:sec:{s}") for s in SECONDS], width=3))
    elif action == "sec" and int(arg) in SECONDS:
        d["secs"] = int(arg)
    elif action == "dest":
        recent = core.db_exec("SELECT chat_id, title FROM league_chats WHERE host_id=? ORDER BY used_at DESC LIMIT 5",
                              (uid,), fetchall=True) or []
        rows = [[(f"🕘 {r['title'][:30]}", f"lg:use:{r['chat_id']}")] for r in recent]
        rows += [[("➕ انتخاب کانال یا گروه", "lg:pick")], [("↩️ بازگشت", "lg:panel")]]
        view = ("📍 پیام ثبت‌نام و سؤال‌ها کجا فرستاده شود؟\n\n"
                "اول ربات را در کانال <b>ادمین</b> کن (دسترسی ارسال پیام).", rows)
    elif action == "use":
        note = set_destination(uid, int(arg))
        if note.startswith("❌"):
            _bot.answer_callback_query(call.id, note[:190], show_alert=True)
            return
    elif action == "pick":
        _bot.answer_callback_query(call.id)
        kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        kb.row(types.KeyboardButton(BTN_PICK_CHANNEL, request_chat=types.KeyboardButtonRequestChat(
            request_id=REQ_CHANNEL, chat_is_channel=True)))
        kb.row(types.KeyboardButton(BTN_PICK_GROUP, request_chat=types.KeyboardButtonRequestChat(
            request_id=REQ_GROUP, chat_is_channel=False)))
        kb.row(BTN_PICK_BACK)
        _bot.send_message(call.message.chat.id,
                          "دکمه‌ی پایین را بزن و مقصد را از لیست انتخاب کن.\n"
                          "اگر دکمه کار نکرد، بفرست: <code>/league @channel_id</code>",
                          parse_mode="HTML", reply_markup=kb)
        return
    elif action == "publish":
        error = publish(uid, _full_name(call.from_user))
        if error:
            _bot.answer_callback_query(call.id, error[:190], show_alert=True)
            return
        _bot.answer_callback_query(call.id, "✅ منتشر شد")
        _show(call, *control(_engine.of_host(uid)))
        return
    _bot.answer_callback_query(call.id)
    _show(call, *(view or panel(uid)))


def on_callback(call):
    try:
        parts = (call.data or "").split(":")
        if parts[1] in ("j", "t", "a"):
            _public_callback(call, parts)
        elif call.message.chat.type == "private":
            _host_callback(call, parts)
        else:
            _bot.answer_callback_query(call.id)
    except Exception as e:
        print(f"[league] callback {call.data!r}: {e!r}")
        try:
            _bot.answer_callback_query(call.id, "❌ مشکلی پیش آمد؛ دوباره تلاش کن.")
        except Exception:
            pass


# ---------- پیام‌ها ----------
def on_open(message):
    uid = message.from_user.id
    if not core.access_gate(message):
        return
    words = (message.text or "").split()
    if len(words) > 1 and words[0].startswith("/") and words[1].startswith("@") and can_host(uid):
        _bot.send_message(message.chat.id, set_destination(uid, words[1]), parse_mode="HTML")
    open_home(message.chat.id, uid)


def on_chat_shared(message):
    uid = message.from_user.id
    if not can_host(uid):
        return
    note = set_destination(uid, message.chat_shared.chat_id)
    _bot.send_message(message.chat.id, note, parse_mode="HTML", reply_markup=core.main_menu_kb(uid))
    open_home(message.chat.id, uid)


def on_team_names(message):
    uid = message.from_user.id
    names = [x.strip() for x in (message.text or "").split("\n") if x.strip()]
    if len(names) != 2 or names[0] == names[1] or any(len(x) > TEAM_NAME_MAX for x in names):
        _bot.send_message(message.chat.id, f"دو اسم متفاوت در دو خط بفرست (هر کدام حداکثر {fa(TEAM_NAME_MAX)} حرف).")
        return
    _naming.discard(uid)
    _draft(uid)["teams"] = names
    open_home(message.chat.id, uid)


def on_review(message):
    """/start lgr_<id>: برای هر شرکت‌کننده باز است، حتی بدون اشتراک؛ فقط جواب‌های خودش را می‌بیند."""
    try:
        lid = int(message.text.split()[1][4:])
    except (IndexError, ValueError):
        return
    for text in review_messages(lid, message.from_user.id):
        _bot.send_message(message.chat.id, text, parse_mode="HTML")


def on_pick_back(message):
    uid = message.from_user.id
    _bot.send_message(message.chat.id, "↩️", reply_markup=core.main_menu_kb(uid))
    open_home(message.chat.id, uid)


def _loop():
    next_grant = 0.0
    while True:
        time.sleep(0.5)
        if time.monotonic() >= next_grant:
            next_grant = time.monotonic() + 60
            grant_vip_coins()
        try:
            _engine.tick()
        except Exception as e:
            print(f"[league] loop: {e!r}")


def setup(bot):
    """ساخت جدول‌ها و موتور و بازیابی مسابقه‌های باز؛ بعد از init_db صدا زده شود."""
    global _engine, _bot, _username
    _bot = bot
    try:
        _username = bot.get_me().username or ""
    except Exception as e:
        print(f"[league] get_me: {e!r}")
    init_tables()
    _engine = Engine(Transport(bot), _save,
                     name_of=lambda uid, fallback: core.get_nickname(uid) or fallback,
                     escrow=escrow, settle=settle, review_url=review_url, bot_username=_username)
    for r in core.db_exec("SELECT id, data FROM leagues WHERE phase IN ('reg','asking','gap','paused')",
                          fetchall=True) or []:
        try:
            _engine.restore(r["id"], json.loads(r["data"]))
        except Exception as e:
            print(f"[league] restore {r['id']}: {e!r}")
    return _engine


def start():
    """بعد از بازیابی بک‌آپ صدا زده می‌شود."""
    setup(_bot)
    threading.Thread(target=_loop, daemon=True, name="league").start()


def register(bot):
    """فقط هندلرها؛ جدول‌ها و ترد در start()."""
    global _bot
    _bot = bot

    def private(m):
        return m.chat.type == "private" and m.from_user is not None

    def is_open(m):
        text = getattr(m, "text", None) or ""
        head = text.split()[0].split("@")[0] if text.startswith("/") else ""
        return private(m) and (head == "/league" or core.normalize_text(text)
                               == core.normalize_text(core.MENU_BUTTONS["league"]))

    def is_naming(m):
        if not private(m) or m.from_user.id not in _naming:
            return False
        if core._is_menu_or_command(m.text) or (m.text or "").startswith("/"):
            _naming.discard(m.from_user.id)
            return False
        return True

    bot.message_handler(content_types=["text"], func=lambda m: private(m)
                        and (m.text or "").startswith("/start lgr_"))(on_review)
    bot.message_handler(content_types=["text"], func=is_naming)(on_team_names)
    bot.message_handler(content_types=["text"], func=is_open)(on_open)
    bot.message_handler(content_types=["text"], func=lambda m: private(m) and m.text == BTN_PICK_BACK)(on_pick_back)
    bot.message_handler(content_types=["chat_shared"],
                        func=lambda m: private(m) and m.chat_shared.request_id in (REQ_CHANNEL, REQ_GROUP))(on_chat_shared)
    bot.callback_query_handler(func=lambda c: (c.data or "").startswith("lg:"))(on_callback)
