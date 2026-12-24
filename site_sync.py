# -*- coding: utf-8 -*-
"""
همگام‌سازی با ابزارهای مطالعه‌ی سایت (فقط ربات مادر).

سایت ← ربات:  /start st_<دقیقه>  (تایمر)  و  /start goal_<ساعت>_<تست>_<صفحه>  (برنامه‌ریز هدف).
ربات ← سایت:  لینک امضاشده‌ی کارنامه (بدون نام و شناسه‌ی کاربر).
ربات و سایت مستقیم به هم وصل نمی‌شوند.
"""
import re
import threading
import time
from datetime import timedelta

from telebot import types

import bot_core as bc
import online_pay

_ST_RE = re.compile(r"^/start(?:@\w+)? st_(\d{1,3})$")
_GOAL_RE = re.compile(r"^/start(?:@\w+)? goal_(\d{1,4})_(\d{1,5})_(\d{1,5})$")
MAX_MINUTES = 960
_done = set()
_lock = threading.Lock()


def report_url(uid: int) -> str:
    u = bc.get_user(uid)
    today = bc.today()
    start = today - timedelta(days=13)
    rows = bc.db_exec("SELECT report_date, SUM(study_hours) AS h FROM reports WHERE user_id=? AND report_date BETWEEN ? AND ? "
                      "GROUP BY report_date", (uid, start.isoformat(), today.isoformat()), fetchall=True) or []
    by_day = {r["report_date"]: r["h"] or 0 for r in rows}
    days = [min(9999, int(round(by_day.get((start + timedelta(days=i)).isoformat(), 0) * 60))) for i in range(14)]
    month = bc.monthly_aggregate(uid)
    values = [int(time.time()), bc.calc_streak(uid), bc.best_streak(uid),
              round(float(month["study_hours"] or 0) * 60), month["tests_count"], month["pages_count"],
              u["monthly_goal_hours"], u["monthly_goal_tests"], u["monthly_goal_pages"]]
    data = ".".join(str(max(0, min(9999999, int(v or 0)))) for v in values[1:])
    data = f"{values[0]}.{data}." + "-".join(map(str, days))
    return f"{online_pay._site()}/study/report?d={data}&s={online_pay._sign('stats|' + data)}"


def stats_buttons(uid: int) -> list:
    """دکمه‌های سایت زیر «آمار من»."""
    if bc.IS_CHILD_BOT or not online_pay.enabled():
        return []
    return [types.InlineKeyboardButton("🌐 کارنامه در سایت", url=report_url(uid)),
            types.InlineKeyboardButton("⏱ تایمر مطالعه", url=f"{online_pay._site()}/study/timer")]


def _confirm_kb(data: str):
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("✅ ثبت کن", callback_data=data),
           types.InlineKeyboardButton("❌ انصراف", callback_data="ss:no"))
    return kb


def ask_minutes(message, minutes: int):
    if not 1 <= minutes <= MAX_MINUTES:
        bc.bot.send_message(message.chat.id, "❌ زمان معتبر نیست.")
        return
    day = bc.today()
    bc.bot.send_message(
        message.chat.id,
        f"⏱ <b>{bc.fmt_num(round(minutes / 60, 2))} ساعت</b> ({minutes} دقیقه) از تایمر سایت\n"
        f"به گزارش <b>{bc.to_jalali(day)}</b> اضافه شود؟",
        reply_markup=_confirm_kb(f"ss:st:{minutes}:{day.isoformat()}"))


def ask_goal(message, hours: int, tests: int, pages: int):
    if not (hours or tests or pages) or hours > 600:
        bc.bot.send_message(message.chat.id, "❌ هدف معتبر نیست.")
        return
    bc.bot.send_message(
        message.chat.id,
        f"🎯 <b>هدف ماهانه از سایت</b>\n📚 ساعت: {hours}\n📝 تست: {tests}\n📖 صفحه: {pages}\n\n"
        "جایگزین هدف فعلی شود؟ (مقدار صفر تغییری نمی‌دهد)",
        reply_markup=_confirm_kb(f"ss:goal:{hours}:{tests}:{pages}"))


def apply(uid: int, parts: list) -> str:
    """اعمال درخواست تأییدشده؛ متن نتیجه را برمی‌گرداند."""
    if parts[0] == "goal":
        hours, tests, pages = (int(x) for x in parts[1:4])
        bc.db_exec("UPDATE users SET monthly_goal_hours=CASE WHEN ?>0 THEN ? ELSE monthly_goal_hours END, "
                   "monthly_goal_tests=CASE WHEN ?>0 THEN ? ELSE monthly_goal_tests END, "
                   "monthly_goal_pages=CASE WHEN ?>0 THEN ? ELSE monthly_goal_pages END WHERE user_id=?",
                   (hours, hours, tests, tests, pages, pages, uid))
        return "✅ هدف ماهانه ثبت شد. پیشرفتش در «📊 آمار من» دیده می‌شود."
    minutes, day = int(parts[1]), parts[2]
    today = bc.today()
    if day not in (today.isoformat(), (today - timedelta(days=1)).isoformat()) or not 1 <= minutes <= MAX_MINUTES:
        return "⌛ این درخواست قدیمی شده؛ از سایت دوباره بفرست."
    old = bc.get_report(uid, day)
    get = lambda key, default: (old[key] if old and old[key] is not None else default)
    total = round(float(get("study_hours", 0)) + minutes / 60, 2)
    if total > 24:
        return "❌ مجموع ساعت آن روز از ۲۴ بیشتر می‌شود؛ ثبت نشد."
    bc.save_report(uid, day, total, int(get("tests_count", 0)), int(get("pages_count", 0)),
                   get("subjects", ""), get("notes", ""), editor_id=uid,
                   hide_tests=int(get("hide_tests", 0)), hide_pages=int(get("hide_pages", 0)))
    return f"✅ ثبت شد. مجموع آن روز: <b>{bc.fmt_num(total)}</b> ساعت · استریک: <b>{bc.calc_streak(uid)}</b> روز"


def register(bot_instance):
    """قبل از هندلرهای عمومی /start ثبت می‌شود."""
    @bot_instance.message_handler(chat_types=["private"], func=lambda m: bool(_ST_RE.match((m.text or "").strip())))
    def on_timer(message):
        if bc.access_gate(message):
            ask_minutes(message, int(_ST_RE.match(message.text.strip()).group(1)))

    @bot_instance.message_handler(chat_types=["private"], func=lambda m: bool(_GOAL_RE.match((m.text or "").strip())))
    def on_goal(message):
        if bc.access_gate(message):
            ask_goal(message, *(int(x) for x in _GOAL_RE.match(message.text.strip()).groups()))

    @bot_instance.callback_query_handler(func=lambda c: (c.data or "").startswith("ss:"))
    def on_confirm(call):
        uid, chat_id = call.from_user.id, call.message.chat.id
        try:
            bot_instance.answer_callback_query(call.id)
            with _lock:          # دو بار زدن دکمه، دو بار اضافه نکند
                key = (chat_id, call.message.message_id)
                if key in _done:
                    return
                _done.add(key)
            try:
                bot_instance.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
            except Exception:
                pass
            parts = call.data.split(":")[1:]
            if parts[0] == "no":
                text = "لغو شد."
            elif not bc.is_allowed(uid) or (bc.is_banned(uid) and not bc.is_staff(uid)):
                text = "⛔ دسترسی فعال نداری."
            else:
                text = apply(uid, parts)
            bot_instance.send_message(chat_id, text, parse_mode="HTML")
        except Exception as e:
            print(f"site_sync error: {type(e).__name__}: {e}")
            bot_instance.send_message(chat_id, "❌ ثبت نشد؛ دوباره از سایت بفرست.")
