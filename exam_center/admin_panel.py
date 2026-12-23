# -*- coding: utf-8 -*-
"""پنل مدیریت مرکز آزمون (ادمین و مالک، چت خصوصی): /examadmin

آمار، برترین‌ها، کارنامه‌ی کاربر (سکه، لغو آزمون گیرکرده، اجازه‌ی شرکت دوباره)،
نمایش/پنهان کردن آزمون‌های آماده، باز/بسته کردن مرکز آزمون و خروجی اکسل.
"""
import html
import io
import sqlite3
import threading
import time

import coins as coins_ledger

from . import config as cfg
from .catalog import chapter_label
from .qmanage import editor_ids

STATE = "exam_admin"
_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _all(conn, lock, sql, params=()):
    with lock:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def _write(conn, lock, *statements):
    with lock:
        try:
            for sql, params in statements:
                conn.execute(sql, params)
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def get_flag(conn, lock, key: str) -> bool:
    return bool(_all(conn, lock, "SELECT 1 FROM exam_settings WHERE key=? AND value='1'", (key,)))


def set_flag(conn, lock, key: str, on: bool) -> None:
    _write(conn, lock, ("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?,?)", (key, "1" if on else "0")))


def user_name(conn, lock, uid: int) -> str:
    try:
        got = _all(conn, lock, "SELECT first_name, last_name FROM users WHERE user_id=?", (uid,))
    except sqlite3.OperationalError:            # جدول کاربران فقط در دیتابیس ربات هست
        got = []
    return " ".join(x for x in (got[0] if got else ()) if x) or str(uid)


def center_stats(conn, lock, now=None) -> dict:
    now = int(now or time.time())
    today = (now + cfg.DAY_OFFSET_SEC) // 86400
    done = "status!='in_progress' AND is_practice=0"
    one = lambda sql, p=(): _all(conn, lock, sql, p)[0][0] or 0
    return {
        "users": one("SELECT COUNT(DISTINCT user_id) FROM attempts"),
        "total": one(f"SELECT COUNT(*) FROM attempts WHERE {done}"),
        "today": one(f"SELECT COUNT(*) FROM attempts WHERE {done} AND (finished_at+?)/86400=?",
                     (cfg.DAY_OFFSET_SEC, today)),
        "week": one(f"SELECT COUNT(*) FROM attempts WHERE {done} AND finished_at>=?", (now - 7 * 86400,)),
        "average": round(one(f"SELECT AVG(score_percent) FROM attempts WHERE {done}"), 1),
        "running": one("SELECT COUNT(*) FROM attempts WHERE status='in_progress'"),
        "coins": one("SELECT SUM(coins) FROM exam_user_stats"),
    }


def adjust_coins(conn, lock, uid: int, delta: int, by=None) -> int:
    """سکه را کم یا زیاد می‌کند (کمتر از صفر نمی‌شود) و مقدار تازه را برمی‌گرداند."""
    return coins_ledger.adjust(conn, lock, uid, delta, by=by)


def remove_attempt(conn, lock, attempt_id: int) -> bool:
    """یک تلاش را پاک می‌کند (برای شرکت دوباره) و سکه و آمار آن را هم برمی‌دارد."""
    with lock:
        try:
            got = conn.execute("SELECT user_id, status, is_practice, correct_count, wrong_count, blank_count, "
                               "coins_awarded FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if not got:
                return False
            uid, status, practice, ok, bad, blank, coins = tuple(got)
            conn.execute("DELETE FROM attempt_answers WHERE attempt_id=?", (attempt_id,))
            conn.execute("DELETE FROM attempts WHERE id=?", (attempt_id,))
            if status != "in_progress":
                questions = ok + bad + (0 if practice else blank)
                before = conn.execute("SELECT coins FROM exam_user_stats WHERE user_id=?", (uid,)).fetchone()
                taken = min(coins, before[0]) if before else 0
                conn.execute(
                    "UPDATE exam_user_stats SET coins=MAX(0, coins-?), total_attempts=MAX(0, total_attempts-1), "
                    "total_questions=MAX(0, total_questions-?), total_correct=MAX(0, total_correct-?), "
                    "best_percent=(SELECT COALESCE(MAX(score_percent), 0) FROM attempts WHERE user_id=? "
                    "AND status!='in_progress' AND is_practice=0) WHERE user_id=?", (coins, questions, ok, uid, uid))
                coins_ledger.log(conn, uid, -taken, "exam_removed", f"exam:{attempt_id}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return True


def hardest_questions(conn, lock, min_answers: int = 5, limit: int = 10):
    """سوال‌های فعال با بیشترین درصد پاسخ غلط: (id، فصل، متن، تعداد پاسخ، درصد غلط)."""
    return [tuple(r) for r in _all(
        conn, lock,
        "SELECT q.id, q.chapter_no, q.text, COUNT(*) AS n, "
        "CAST(ROUND(100.0 * SUM(aa.is_correct=0) / COUNT(*)) AS INTEGER) AS wrong "
        "FROM attempt_answers aa JOIN questions q ON q.id=aa.question_id "
        "WHERE aa.is_correct IS NOT NULL AND q.is_active=1 "
        "AND q.id NOT IN (SELECT question_id FROM deleted_questions) "
        "GROUP BY q.id HAVING COUNT(*)>=? AND SUM(aa.is_correct=0)>0 "
        "ORDER BY wrong DESC, n DESC, q.id LIMIT ?", (min_answers, limit))]


def blocked_users(conn, lock) -> list:
    rows = _all(conn, lock, "SELECT key FROM exam_settings WHERE key LIKE 'block:%' ORDER BY key")
    return [int(r[0].split(":")[1]) for r in rows]


def set_blocked(conn, lock, uid: int, on: bool) -> None:
    sql = ("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?, '1')" if on
           else "DELETE FROM exam_settings WHERE key=?")
    _write(conn, lock, (sql, (f"block:{uid}",)))


def suspicious_attempts(conn, lock, now=None, limit: int = 10) -> list:
    """آزمون‌های ۷ روز اخیر با نمره‌ی بالا و پاسخ خیلی سریع: (کاربر، عنوان، درصد، ثانیه به‌ازای هر پاسخ)."""
    since = int(time.time() if now is None else now) - 7 * 86400
    return [tuple(r) for r in _all(
        conn, lock,
        "SELECT user_id, title, score_percent, ROUND(1.0*time_spent_sec/(correct_count+wrong_count), 1) AS pace "
        "FROM attempts WHERE status='submitted' AND is_practice=0 AND finished_at>=? "
        "AND correct_count+wrong_count>=5 AND score_percent>=80 "
        "AND 1.0*time_spent_sec/(correct_count+wrong_count)<5 ORDER BY pace, id DESC LIMIT ?", (since, limit))]


def export_coin_history(conn, lock) -> bytes:
    from openpyxl import Workbook
    from excel_safety import neutralize
    wb = Workbook()
    ws = wb.active
    ws.sheet_view.rightToLeft = True
    ws.append(["تاریخ (تهران)", "نام", "شناسه‌ی کاربر", "نوع", "تغییر", "موجودی بعد", "توسط ادمین"])
    names = {}
    for at, uid, kind, amount, after, by in _all(
            conn, lock, "SELECT created_at, user_id, kind, amount, balance_after, by_admin FROM coin_tx ORDER BY id"):
        if uid not in names:
            names[uid] = user_name(conn, lock, uid)
        ws.append([at, names[uid], uid, coins_ledger.KIND_LABEL.get(kind, kind), amount, after, by])
    neutralize(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def participants(conn, lock) -> list:
    """کاربرانی که دست‌کم یک آزمون داده‌اند و مسدود نیستند."""
    ids = [r[0] for r in _all(conn, lock, "SELECT DISTINCT user_id FROM attempts ORDER BY user_id")]
    if _all(conn, lock, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"):
        banned = {r[0] for r in _all(conn, lock, "SELECT user_id FROM users WHERE is_banned=1")}
        ids = [u for u in ids if u not in banned]
    blocked = set(blocked_users(conn, lock))
    return [u for u in ids if u not in blocked]


def broadcast(bot, ids, text: str, pause: float = 0.05):
    """متن را برای همه می‌فرستد؛ (موفق، ناموفق) برمی‌گرداند."""
    sent = failed = 0
    for uid in ids:
        try:
            bot.send_message(uid, "📣 <b>پیام مرکز آزمون</b>\n\n" + html.escape(text), parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        time.sleep(pause)          # محدودیت سرعت تلگرام
    return sent, failed


def last_week(now=None) -> int:
    """شماره‌ی روزِ شنبه‌ی آخرین هفته‌ی «تمام‌شده» (هم‌خوان با رتبه‌بندی هفتگی)."""
    day = (int(time.time() if now is None else now) + cfg.DAY_OFFSET_SEC) // 86400
    return day - (day - 2) % 7 - 7


def week_winners(conn, lock, week: int) -> list:
    """برندگان جایزه‌دار آن هفته: (رتبه، کاربر، سکه‌ی هفته، جایزه). امتیاز برابر = رتبه‌ی برابر."""
    with lock:
        prizes = coins_ledger.rules(conn)
    sql = ("SELECT user_id, SUM(coins_awarded) FROM attempts WHERE status!='in_progress' "
           "AND (finished_at+?)/86400 BETWEEN ? AND ? GROUP BY user_id HAVING SUM(coins_awarded)>0 "
           "ORDER BY 2 DESC, user_id")
    rows = [tuple(r) for r in _all(conn, lock, sql, (cfg.DAY_OFFSET_SEC, week, week + 6))]
    if _all(conn, lock, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"):
        banned = {r[0] for r in _all(conn, lock, "SELECT user_id FROM users WHERE is_banned=1")}
        rows = [r for r in rows if r[0] not in banned]
    blocked = set(blocked_users(conn, lock))
    rows = [r for r in rows if r[0] not in blocked]
    out, rank, prev = [], 0, None
    for i, (uid, earned) in enumerate(rows):
        if earned != prev:
            rank, prev = i + 1, earned
        if rank > 3:
            break
        if prizes[f"rule_week_{rank}"]:
            out.append((rank, uid, earned, prizes[f"rule_week_{rank}"]))
    return out


def week_paid(conn, lock, week: int) -> bool:
    return bool(_all(conn, lock, "SELECT 1 FROM exam_settings WHERE key=?", (f"paid_week:{week}",)))


def pay_week(conn, lock, week: int, by=None) -> list:
    """جایزه‌ی یک هفته را فقط یک بار و یک‌جا واریز می‌کند؛ لیست واریزشده‌ها را برمی‌گرداند."""
    winners = week_winners(conn, lock, week)
    if not winners:
        return []
    with lock:
        try:
            if conn.execute("INSERT OR IGNORE INTO exam_settings (key, value) VALUES (?, '1')",
                            (f"paid_week:{week}",)).rowcount != 1:
                conn.rollback()
                return []
            for _, uid, _, prize in winners:
                conn.execute("INSERT OR IGNORE INTO exam_user_stats (user_id) VALUES (?)", (uid,))
                conn.execute("UPDATE exam_user_stats SET coins=coins+? WHERE user_id=?", (prize, uid))
                coins_ledger.log(conn, uid, prize, "weekly", f"week:{week}", by=by)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return winners


AUTO_KEY = "auto_week_from"      # نبودنش یعنی خاموش؛ مقدارش: اولین هفته‌ای که هنوز خودکار بررسی نشده


def auto_from(conn, lock):
    got = _all(conn, lock, "SELECT value FROM exam_settings WHERE key=?", (AUTO_KEY,))
    return int(got[0][0]) if got and str(got[0][0]).isdecimal() else None


def set_auto_pay(conn, lock, on: bool, now=None) -> None:
    """روشن کردن از «همین هفته‌ی در جریان» حساب می‌شود؛ هفته‌های قبل خودکار واریز نمی‌شوند."""
    if not on:
        _write(conn, lock, ("DELETE FROM exam_settings WHERE key=?", (AUTO_KEY,)))
    elif auto_from(conn, lock) is None:          # دوباره زدنِ «روشن» نقطه‌ی شروع را جابه‌جا نمی‌کند
        _write(conn, lock, ("INSERT OR REPLACE INTO exam_settings (key, value) VALUES (?,?)",
                            (AUTO_KEY, str(last_week(now) + 7))))


def auto_pay(conn, lock, now=None) -> list:
    """هفته‌های تمام‌شده‌ی بررسی‌نشده را واریز می‌کند؛ [(هفته، برندگان)] برمی‌گرداند."""
    week, done = auto_from(conn, lock), []
    while week is not None and week <= last_week(now):
        winners = pay_week(conn, lock, week)     # اگر دستی واریز شده باشد دوباره نمی‌دهد
        if winners:
            done.append((week, winners))
        # فقط اگر در این فاصله خاموش نشده باشد جلو می‌رود
        _write(conn, lock, ("UPDATE exam_settings SET value=? WHERE key=?", (str(week + 7), AUTO_KEY)))
        week = week + 7 if auto_from(conn, lock) is not None else None
    return done


def notify_winners(bot, winners) -> None:
    for rank, user, _, prize in winners:
        try:
            bot.send_message(user, f"🏅 تبریک! رتبه‌ی {rank} هفته شدی و {prize} سکه جایزه گرفتی.")
        except Exception:
            pass
        time.sleep(0.05)


def run_auto_pay(bot, conn, lock) -> None:
    """از ترد دوره‌ای مرکز آزمون صدا زده می‌شود."""
    import bot_core
    done = auto_pay(conn, lock)
    if not done:
        return
    bot_core.send_auto_backup()
    for week, winners in done:
        bot_core.audit(0, "exam_week_prize_auto", 0, f"week={week} users={len(winners)}")
        notify_winners(bot, winners)
        total = sum(w[3] for w in winners)
        for admin in bot_core.ADMIN_IDS:
            try:
                bot.send_message(admin, f"🏅 جایزه‌ی هفتگی خودکار واریز شد: {len(winners)} نفر، {total} سکه.")
            except Exception:
                pass


def daily_report(conn, lock, now=None) -> list:
    """۷ روز اخیر، از امروز به عقب: (روز، آزمون، کاربر، میانگین درصد، سکه). تمرین حساب نمی‌شود."""
    day = (int(time.time() if now is None else now) + cfg.DAY_OFFSET_SEC) // 86400
    got = {r[0]: tuple(r[1:]) for r in _all(
        conn, lock,
        "SELECT (finished_at+?)/86400 AS d, COUNT(*), COUNT(DISTINCT user_id), ROUND(AVG(score_percent),1), "
        "SUM(coins_awarded) FROM attempts WHERE status!='in_progress' AND is_practice=0 "
        "AND (finished_at+?)/86400>? GROUP BY d", (cfg.DAY_OFFSET_SEC, cfg.DAY_OFFSET_SEC, day - 7))}
    return [(d, *got.get(d, (0, 0, 0, 0))) for d in range(day, day - 7, -1)]


def idle_participants(conn, lock, days: int = 7, now=None) -> list:
    """شرکت‌کننده‌هایی که در این چند روز هیچ آزمونی شروع نکرده‌اند."""
    since = int(time.time() if now is None else now) - days * 86400
    active = {r[0] for r in _all(conn, lock, "SELECT DISTINCT user_id FROM attempts WHERE started_at>=?", (since,))}
    return [u for u in participants(conn, lock) if u not in active]


def export_results(conn, lock, exam_id=None) -> bytes:
    """کارنامه‌های تمام‌شده (همه یا یک آزمون) به اکسل."""
    from openpyxl import Workbook
    from excel_safety import neutralize
    sql = ("SELECT user_id, title, score_percent, correct_count, wrong_count, blank_count, time_spent_sec, "
           "coins_awarded, finished_at FROM attempts WHERE status!='in_progress' AND is_practice=0")
    params = ()
    if exam_id is not None:
        sql, params = sql + " AND exam_id=?", (exam_id,)
        sql += " ORDER BY score_percent DESC, time_spent_sec"
    else:
        sql += " ORDER BY finished_at"
    wb = Workbook()
    ws = wb.active
    ws.sheet_view.rightToLeft = True
    ws.append(["نام", "شناسه‌ی کاربر", "آزمون", "درصد", "درست", "غلط", "نزده", "زمان (ثانیه)", "سکه", "تاریخ (تهران)"])
    names = {}
    for uid, title, percent, ok, bad, blank, spent, coins, at in _all(conn, lock, sql, params):
        if uid not in names:
            names[uid] = user_name(conn, lock, uid)
        when = time.strftime("%Y-%m-%d %H:%M", time.gmtime((at or 0) + cfg.DAY_OFFSET_SEC))
        ws.append([names[uid], uid, title, percent, ok, bad, blank, spent, coins, when])
    neutralize(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def send_results(bot, conn, lock, chat: int, exam_id=None) -> None:
    data = io.BytesIO(export_results(conn, lock, exam_id))
    data.name = "exam_results.xlsx"
    bot.send_document(chat, data, caption="📤 کارنامه‌های آزمون")


def register_admin_panel(bot, conn, lock) -> None:
    from telebot import types
    import bot_core

    asked = {}                 # uid → ("user",) یا ("coins", کاربر) یا ("rule", کلید) یا ("msg",)
    drafts = {}                # uid → متن پیام همگانیِ در انتظار تأیید

    def backup():
        threading.Thread(target=bot_core.send_auto_backup, daemon=True).start()

    def say(chat, text, rows=None):
        k = None
        if rows:
            k = types.InlineKeyboardMarkup()
            for r in rows:
                k.row(*[types.InlineKeyboardButton(t, callback_data="xa:" + d) for t, d in r])
        bot.send_message(chat, text, reply_markup=k, parse_mode="HTML")

    back = [("🏠 پنل", "home")]       # در say به دکمه‌های «بازگشت به بخش» تبدیل می‌شود
    section = {}                     # چت خصوصی → بخشی که ادمین در آن است

    # بخش → (عنوان، فقط ادمین، ردیف‌های دکمه)
    SECTIONS = {
        "users": ("👥 کاربران", False, [
            [("👤 کارنامه‌ی کاربر", "user"), ("🏆 برترین‌ها", "top")],
            [("🕵️ آزمون‌های مشکوک", "sus"), ("⛔ مسدودها", "blocked")]]),
        "exams": ("📚 آزمون‌ها و سوال‌ها", False, [
            [("📚 آزمون‌های آماده", "ready:0"), ("🧩 سخت‌ترین سوال‌ها", "hard")],
            [("✏️ مدیریت سوال‌ها", "qe:home")]]),
        "stats": ("📊 آمار و خروجی", False, [
            [("📊 آمار کلی", "stats"), ("📈 گزارش ۷ روز", "report")],
            [("📤 اکسل کارنامه‌ها", "xls")]]),
        "coins": ("🪙 سکه و جایزه", True, [       # سکه ارزش پولی دارد؛ فقط دست ادمین
            [("💱 ارزش و تبدیل سکه", "cx:admin")],
            [("🎯 قوانین گرفتن سکه", "rules"), ("🏅 جایزه‌ی هفتگی", "week")],
            [("📒 اکسل تاریخچه‌ی سکه", "coinxls")]]),
        "msgs": ("📣 پیام‌ها", True, [
            [("📣 به همه‌ی شرکت‌کننده‌ها", "msg")],
            [("💤 یادآوری به غیرفعال‌ها", "idle")]]),
    }
    PARENT = {act.split(":")[0]: key for key, (_, _, rows) in SECTIONS.items()
              for row in rows for _, act in row if ":" not in act or act.startswith("ready")}

    def button(label, data):
        # «qe:» و «cx:» دکمه‌های ماژول‌های دیگرند و پیشوند پنل نمی‌گیرند
        return types.InlineKeyboardButton(label, callback_data=data if data.startswith(("qe:", "cx:")) else "xa:" + data)

    def nav(chat) -> list:
        key = section.get(chat)
        return ([("↩️ " + SECTIONS[key][0], f"m:{key}")] if key else []) + back

    def say(chat, text, rows=None):
        k = None
        if rows:
            k = types.InlineKeyboardMarkup()
            for r in rows:
                r = nav(chat) if r is back else r
                k.row(*[button(t, d) for t, d in r])
        bot.send_message(chat, text, reply_markup=k, parse_mode="HTML")

    def home(chat, uid):
        section.pop(chat, None)
        closed = get_flag(conn, lock, "closed")
        keys = [k for k, (_, admin_only, _) in SECTIONS.items() if not admin_only or bot_core.is_admin(uid)]
        items = [(SECTIONS[k][0], f"m:{k}") for k in keys]
        say(chat, "⚙️ <b>مدیریت مرکز آزمون</b>\nوضعیت: " + ("🔴 بسته" if closed else "🟢 باز")
            + "\n\nیک بخش را انتخاب کن:",
            [items[i:i + 2] for i in range(0, len(items), 2)]
            + [[("🟢 باز کردن مرکز آزمون" if closed else "🔴 بستن مرکز آزمون", f"close:{int(not closed)}")],
               [("✖️ خروج", "exit")]])

    def show_section(chat, key):
        section[chat] = key
        title, _, rows = SECTIONS[key]
        say(chat, f"<b>{title}</b>", rows + [list(back)])   # کپی: روی صفحه‌ی خودِ بخش فقط «پنل»

    def show_user(chat, uid):
        stats = _all(conn, lock, "SELECT coins, total_attempts, total_questions, total_correct, best_percent "
                                 "FROM exam_user_stats WHERE user_id=?", (uid,))
        coins, n, total, ok, best = stats[0] if stats else (0, 0, 0, 0, 0)
        lines = [f"👤 <b>{html.escape(user_name(conn, lock, uid))}</b> <code>{uid}</code>",
                 f"🪙 سکه: {coins} • آزمون: {n} • سوال: {total} • درست: {ok} • بهترین: {best}٪", ""]
        blocked = uid in blocked_users(conn, lock)
        if blocked:
            lines.insert(2, "⛔ <b>از مرکز آزمون مسدود است</b>")
        rows = []
        for i, (aid, title, status, percent) in enumerate(_all(
                conn, lock, "SELECT id, title, status, score_percent FROM attempts WHERE user_id=? "
                            "ORDER BY id DESC LIMIT 8", (uid,)), 1):
            running = status == "in_progress"
            lines.append(f"{i}) {html.escape(title[:60])} — {'⏳ در جریان' if running else f'{percent}٪'}")
            rows.append([(f"🗑 لغو آزمون {i}" if running else f"🔁 شرکت دوباره {i}", f"rm:{aid}:{uid}")])
        say(chat, "\n".join(lines),
            rows + [[("➕➖ سکه", f"coins:{uid}"), ("🔄 تازه‌سازی", f"u:{uid}")],
                    [("✅ رفع مسدودی آزمون" if blocked else "⛔ مسدود از آزمون", f"block:{uid}:{int(not blocked)}")],
                    back])

    def show_rules(chat):
        with lock:
            now = coins_ledger.rules(conn)
        lines = ["🎯 <b>قوانین سکه</b>\n"]
        items = [(k, v[0]) for k, v in coins_ledger.RULES.items() if v[2]]
        lines += [f"• {label}: <b>{now[key]}</b>" for key, label in items]
        lines.append(f"\nآزمون با کمتر از {cfg.COINS_MIN_ANSWERED} پاسخ، تمرین و مرور سکه ندارند.\n"
                     "تغییرها فقط روی آزمون‌هایی که از این به بعد تمام می‌شوند اثر دارد.")
        say(chat, "\n".join(lines),
            [[("✏️ " + label, f"rule:{key}")] for key, label in items] + [back])

    def show_hard(chat):
        rows = hardest_questions(conn, lock)
        if not rows:
            return say(chat, "هنوز سوالی با دست‌کم ۵ پاسخ و خطا نداریم.", [back])
        lines = ["🧩 <b>سخت‌ترین سوال‌ها</b>\nدرصد غلط زیاد ممکن است نشانه‌ی کلید اشتباه یا متن مبهم باشد.\n"]
        for i, (_, chapter, text, n, wrong) in enumerate(rows, 1):
            lines.append(f"{i}) <b>{wrong}٪ غلط</b> از {n} پاسخ • {chapter_label(chapter)}\n"
                         f"{html.escape(text[:90])}")
        buttons = [types.InlineKeyboardButton(f"✏️ سوال {i}", callback_data=f"qe:v:{r[0]}")
                   for i, r in enumerate(rows, 1)]
        k = types.InlineKeyboardMarkup()
        for i in range(0, len(buttons), 5):
            k.row(*buttons[i:i + 5])
        k.row(*[button(t, d) for t, d in nav(chat)])
        bot.send_message(chat, "\n".join(lines), reply_markup=k, parse_mode="HTML")

    def audience(idle: bool) -> list:
        return idle_participants(conn, lock) if idle else participants(conn, lock)

    def day_label(day: int) -> str:
        date = time.strftime("%Y-%m-%d", time.gmtime(day * 86400))
        return bot_core.to_jalali_str(date)

    def show_week(chat):
        week = last_week()
        with lock:
            prizes = coins_ledger.rules(conn)
        lines = [f"🏅 <b>جایزه‌ی برترین‌های هفته</b>\nهفته‌ی تمام‌شده: {day_label(week)} تا {day_label(week + 6)}\n",
                 "جایزه‌ها (سکه): " + " • ".join(f"{n}) {prizes[f'rule_week_{n}']}" for n in (1, 2, 3)), ""]
        winners = week_winners(conn, lock, week)
        rows = []
        if week_paid(conn, lock, week):
            lines.append("✅ جایزه‌ی این هفته واریز شده است.")
        elif not winners:
            lines.append("برنده‌ای نیست، یا جایزه‌ها هنوز تعیین نشده‌اند.")
        else:
            lines += [f"رتبه {rank}: {html.escape(user_name(conn, lock, u))} <code>{u}</code> "
                      f"({earned} سکه در هفته) ← +{prize}" for rank, u, earned, prize in winners[:20]]
            if len(winners) > 20:
                lines.append(f"… و {len(winners) - 20} نفر دیگر")
            total = sum(w[3] for w in winners)
            price = coins_ledger.load(conn, lock).sell_price
            lines.append(f"\nجمع: <b>{total}</b> سکه" + (f" (معادل {total * price:,} تومان)" if price else ""))
            rows.append([("✅ واریز جایزه", f"pay:{week}")])
        auto = auto_from(conn, lock) is not None
        lines.append("\n🔁 واریز خودکار: <b>" + ("روشن ✅" if auto else "خاموش ⛔") + "</b>")
        if auto:
            lines.append("هر شنبه، کمی بعد از نیمه‌شب، جایزه‌ی هفته‌ی تمام‌شده واریز می‌شود.")
            if not any(prizes[f"rule_week_{n}"] for n in (1, 2, 3)):
                lines.append("⚠️ هنوز هیچ جایزه‌ای تعیین نشده؛ چیزی واریز نمی‌شود.")
        rows.append([(f"✏️ جایزه‌ی {n}", f"rule:rule_week_{n}") for n in (1, 2, 3)])
        rows.append([("⛔ خاموش کردن واریز خودکار" if auto else "🔁 روشن کردن واریز خودکار", f"auto:{int(not auto)}")])
        say(chat, "\n".join(lines), rows + [back])

    def show_report(chat):
        lines = ["📈 <b>۷ روز اخیر</b> (بدون تمرین)\n"]
        for day, n, users, average, earned in daily_report(conn, lock):
            lines.append(f"<b>{day_label(day)}</b>: {n} آزمون • {users} کاربر • میانگین {average}٪ • 🪙{earned}"
                         if n else f"<b>{day_label(day)}</b>: —")
        say(chat, "\n".join(lines), [back])

    def show_blocked(chat):
        ids = blocked_users(conn, lock)
        rows = [[("👤 " + user_name(conn, lock, u)[:40], f"u:{u}")] for u in ids[:30]]
        say(chat, f"⛔ <b>مسدودهای مرکز آزمون</b>: {len(ids)} نفر\n"
                  "برای مسدود یا آزاد کردن، صفحه‌ی کارنامه‌ی کاربر را باز کن.", rows + [back])

    def show_suspicious(chat):
        found = suspicious_attempts(conn, lock)
        if not found:
            return say(chat, "در ۷ روز اخیر مورد مشکوکی نبود. ✅", [back])
        lines = ["🕵️ <b>آزمون‌های مشکوک (۷ روز اخیر)</b>\nنمره‌ی ۸۰٪ به بالا با کمتر از ۵ ثانیه برای هر پاسخ. "
                 "این فقط نشانه است و تقلب را ثابت نمی‌کند.\n"]
        rows = []
        for i, (u, title, percent, pace) in enumerate(found, 1):
            lines.append(f"{i}) {html.escape(user_name(conn, lock, u))} <code>{u}</code> — {percent}٪ • "
                         f"{pace} ثانیه/سوال\n{html.escape((title or '')[:60])}")
            rows.append([(f"👤 بررسی مورد {i}", f"u:{u}")])
        say(chat, "\n".join(lines), rows + [back])

    def show_ready(chat, page):
        chapters = [r[0] for r in _all(conn, lock, "SELECT DISTINCT chapter_no FROM exams WHERE id NOT IN "
                                       "(SELECT exam_id FROM exam_questions) ORDER BY chapter_no")]
        size = 24
        page = max(0, min(page, (len(chapters) - 1) // size))
        buttons = []
        for ch in chapters[page * size:(page + 1) * size]:
            key = "all" if ch is None else ch
            hidden = get_flag(conn, lock, f"hide_ch:{key}")
            label = "آزمون جامع تصادفی" if ch is None else chapter_label(ch)
            buttons.append((("🔴 " if hidden else "🟢 ") + label, f"tog:{key}:{page}"))
        nav = ([("◀️ قبلی", f"ready:{page - 1}")] if page else []) + (
            [("بعدی ▶️", f"ready:{page + 1}")] if (page + 1) * size < len(chapters) else [])
        say(chat, "📚 آزمون‌های آماده‌ی کدام فصل دیده شود؟ (با لمس هر فصل عوض می‌شود)\n"
                  "آزمون دلخواه کاربر از این تنظیم اثر نمی‌گیرد.",
            [buttons[i:i + 2] for i in range(0, len(buttons), 2)] + ([nav] if nav else []) + [back])

    def private_editor(m) -> bool:
        return m.chat.type == "private" and m.from_user.id in editor_ids()

    def waiting(m) -> bool:
        if not private_editor(m) or m.from_user.id not in asked:
            return False
        s = bot_core.get_state(m.from_user.id)
        t = m.text or ""
        menu = set(bot_core.MENU_BUTTONS.values()) | set(bot_core.ADMIN_BUTTONS.values())
        if not s or s.get("state") != STATE or t.startswith("/") or t in menu:
            asked.pop(m.from_user.id, None)
            if s and s.get("state") == STATE:
                bot_core.clear_state(m.from_user.id)
            return False
        return True

    @bot.message_handler(commands=["examadmin"], func=private_editor)
    def cmd_examadmin(m):
        bot_core.clear_state(m.from_user.id)
        asked.pop(m.from_user.id, None)
        home(m.chat.id, m.from_user.id)

    @bot.message_handler(content_types=["text"], func=waiting)
    def on_text(m):
        uid = m.from_user.id
        kind, *arg = asked[uid]
        if kind in ("rule", "msg") and not bot_core.is_admin(uid):
            asked.pop(uid)
            return
        if kind == "msg":
            body = m.text.strip()
            if len(body) > 3000:
                return say(m.chat.id, "⚠️ پیام باید حداکثر ۳۰۰۰ نویسه باشد. کوتاه‌تر بفرست.", [back])
            asked.pop(uid)
            bot_core.clear_state(uid)
            idle = arg[0] == "idle"
            count = len(audience(idle))
            if not count:
                return say(m.chat.id, "فعلاً گیرنده‌ای وجود ندارد.", [back])
            drafts[uid] = (body, idle)
            return say(m.chat.id, f"این پیام برای <b>{count}</b> نفر فرستاده شود؟\n\n"
                                  f"{html.escape(body)}", [[("✅ ارسال", "send"), ("✖️ انصراف", "home")]])
        text = m.text.strip().translate(_FA)
        sign = -1 if text.startswith("-") else 1
        number = text.lstrip("+-") if kind == "coins" else text
        if not number.isdecimal() or len(number) > 15:
            return say(m.chat.id, "⚠️ فقط عدد بفرست.", [back])
        asked.pop(uid)
        bot_core.clear_state(uid)
        if kind == "user":
            return show_user(m.chat.id, int(number))
        if kind == "rule":
            try:
                coins_ledger.set_rule(conn, lock, arg[0], int(number))
            except coins_ledger.CoinError as e:
                say(m.chat.id, "⚠️ " + str(e))
            else:
                bot_core.audit(uid, "exam_coin_rule", 0, f"{arg[0]}={int(number)}")
                backup()
            return (show_week if arg[0].startswith("rule_week_") else show_rules)(m.chat.id)
        adjust_coins(conn, lock, arg[0], sign * int(number), by=uid)
        backup()
        show_user(m.chat.id, arg[0])

    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("xa:"))
    def on_button(c):
        uid, chat = c.from_user.id, c.message.chat.id
        if uid not in editor_ids() or c.message.chat.type != "private":
            return bot.answer_callback_query(c.id, "⛔ فقط ادمین، در چت خصوصی", show_alert=True)
        bot.answer_callback_query(c.id)
        act, *args = c.data[3:].split(":")
        asked.pop(uid, None)
        if act in ("rules", "rule", "msg", "send", "idle", "week", "pay", "auto", "block", "coinxls") and not bot_core.is_admin(uid):
            return say(chat, "⛔ این بخش فقط برای ادمین است.", [back])
        draft = drafts.pop(uid, None)          # هر دکمه‌ی دیگر پیش‌نویس را دور می‌ریزد
        if act in PARENT:                      # دکمه‌ی قدیمیِ بالای چت هم «بازگشت» درست بدهد
            section[chat] = PARENT[act]
        if act == "m":
            if args[0] in SECTIONS and (bot_core.is_admin(uid) or not SECTIONS[args[0]][1]):
                show_section(chat, args[0])
            else:
                say(chat, "⛔ این بخش فقط برای ادمین است.", [back])
        elif act == "home":
            home(chat, uid)
        elif act == "hard":
            show_hard(chat)
        elif act == "rules":
            show_rules(chat)
        elif act == "rule" and args[0] in coins_ledger.RULES:
            asked[uid] = ("rule", args[0])
            bot_core.set_state(uid, STATE, {})
            say(chat, f"مقدار تازه‌ی «{coins_ledger.RULES[args[0]][0]}» را بفرست:", [back])
        elif act in ("msg", "idle"):
            asked[uid] = ("msg", "idle" if act == "idle" else "all")
            bot_core.set_state(uid, STATE, {})
            who = (f"\nگیرنده‌ها: کسانی که ۷ روز اخیر آزمونی شروع نکرده‌اند ({len(audience(True))} نفر)."
                   if act == "idle" else "")
            say(chat, "متن پیام را بفرست. قبل از ارسال، تأیید می‌گیرم." + who, [back])
        elif act == "sus":
            show_suspicious(chat)
        elif act == "blocked":
            show_blocked(chat)
        elif act == "block":
            target, on = int(args[0]), args[1] == "1"
            set_blocked(conn, lock, target, on)
            bot_core.audit(uid, "exam_block" if on else "exam_unblock", target, "")
            backup()
            show_user(chat, target)
        elif act == "coinxls":
            data = io.BytesIO(export_coin_history(conn, lock))
            data.name = "coin_history.xlsx"
            bot.send_document(chat, data, caption="📒 تاریخچه‌ی سکه")
        elif act == "report":
            show_report(chat)
        elif act == "week":
            show_week(chat)
        elif act == "auto":
            set_auto_pay(conn, lock, args[0] == "1")
            bot_core.audit(uid, "exam_week_auto", 0, f"on={args[0]}")
            backup()
            show_week(chat)
        elif act == "pay":
            winners = pay_week(conn, lock, int(args[0]), by=uid)
            if not winners:
                say(chat, "چیزی واریز نشد (قبلاً واریز شده یا برنده‌ای نیست).", [back])
                return
            bot_core.audit(uid, "exam_week_prize", 0, f"week={args[0]} users={len(winners)}")
            backup()

            threading.Thread(target=notify_winners, args=(bot, winners), daemon=True).start()
            say(chat, f"✅ جایزه‌ی {len(winners)} نفر واریز شد.", [back])
        elif act == "send":
            if not draft:          # دوبار لمس کردن دوبار نمی‌فرستد
                return say(chat, "پیش‌نویسی در انتظار ارسال نیست.", [back])
            text, idle = draft
            ids = audience(idle)
            bot_core.audit(uid, "exam_broadcast", 0, f"users={len(ids)} idle={int(idle)}")
            say(chat, f"⏳ ارسال به {len(ids)} نفر شروع شد.")

            def run():
                sent, failed = broadcast(bot, ids, text)
                say(chat, f"✅ ارسال تمام شد. موفق: {sent} • ناموفق: {failed}", [back])

            threading.Thread(target=run, daemon=True).start()
        elif act == "exit":
            bot_core.clear_state(uid)
            say(chat, "از پنل خارج شدی.")
        elif act == "stats":
            x = center_stats(conn, lock)
            say(chat, f"📊 <b>آمار مرکز آزمون</b>\n👥 کاربران: {x['users']}\n📝 آزمون تمام‌شده: {x['total']}\n"
                      f"📅 امروز: {x['today']} • ۷ روز اخیر: {x['week']}\n🎯 میانگین درصد: {x['average']}\n"
                      f"⏳ در جریان: {x['running']}\n🪙 مجموع سکه‌ها: {x['coins']}", [back])
        elif act == "top":
            got = _all(conn, lock, "SELECT user_id, coins, total_attempts, best_percent FROM exam_user_stats "
                                   "ORDER BY coins DESC, best_percent DESC LIMIT 15")
            lines = [f"{i}) {html.escape(user_name(conn, lock, u))} <code>{u}</code> — 🪙{co} • {n} آزمون • {b}٪"
                     for i, (u, co, n, b) in enumerate(got, 1)]
            say(chat, "🏆 <b>برترین‌ها</b>\n" + ("\n".join(lines) or "هنوز کسی آزمون نداده."), [back])
        elif act == "user":
            asked[uid] = ("user",)
            bot_core.set_state(uid, STATE, {})
            say(chat, "شناسه‌ی عددی کاربر را بفرست:", [back])
        elif act == "u":
            show_user(chat, int(args[0]))
        elif act == "coins":
            if not bot_core.is_admin(uid):
                return say(chat, "⛔ تغییر سکه فقط برای ادمین است.", [back])
            asked[uid] = ("coins", int(args[0]))
            bot_core.set_state(uid, STATE, {})
            say(chat, "چند سکه؟ برای کم کردن با منفی بفرست (مثل <code>20</code> یا <code>-5</code>).", [back])
        elif act == "rm":
            warn = ("\n⚠️ پاداش کیف پولِ این آزمون برنمی‌گردد و شرکت دوباره پاداش تازه می‌دهد."
                    if coins_ledger.load(conn, lock).auto_reward > 0 else "")
            say(chat, "این آزمونِ کاربر پاک شود؟ نمره و سکه‌ی آن هم برداشته می‌شود." + warn,
                [[("✅ بله", f"rmok:{args[0]}:{args[1]}"), ("✖️ نه", f"u:{args[1]}")]])
        elif act == "rmok":
            if remove_attempt(conn, lock, int(args[0])):
                backup()
            show_user(chat, int(args[1]))
        elif act == "ready":
            show_ready(chat, int(args[0]))
        elif act == "tog":
            key = f"hide_ch:{args[0]}"
            set_flag(conn, lock, key, not get_flag(conn, lock, key))
            backup()
            show_ready(chat, int(args[1]))
        elif act == "close":
            set_flag(conn, lock, "closed", args[0] == "1")
            backup()
            home(chat, uid)
        elif act == "xls":
            send_results(bot, conn, lock, chat)
