# -*- coding: utf-8 -*-
"""احوال‌پرسی مهربان از کسی که مدتی فعالیت نداشته. پیش‌فرض خاموش؛ ادمین از تنظیمات روشن می‌کند.

وضعیت هر کاربر در جدول settings می‌ماند (nudge:<uid>) تا با بک‌آپ برگردد.
"""
import json
import random
import time
from datetime import date, datetime

from telebot import types

MAX_PER_STREAK = 3        # بعد از سه پیام بی‌جواب، دیگر مزاحم نمی‌شویم
MAX_SILENT_DAYS = 60      # کسی که خیلی وقت است رفته پیام نمی‌گیرد
PER_TICK = 20
HOURS = range(16, 20)     # ساعت تهران
DAY_CHOICES = [2, 3, 5, 7, 14]

TEXTS = [
    "سلام عزیزم 🌷 چند روزه ازت خبری نیست، دلم خواست حالت رو بپرسم. خوبی؟",
    "سلام 💛 جات خالی بود. اوضاعت چطوره؟",
    "هی، سلام 🌱 هر وقت آماده بودی، حتی با نیم ساعت هم می‌شه دوباره شروع کرد. حالت چطوره؟",
]
REPLIES = {
    "fine": "چه خوب 💛 پس هر وقت خوندی، گزارشش رو برام ثبت کن. منتظرتم 🌱",
    "busy": "کاملاً می‌فهمم 🤝 فشار نیار؛ امروز فقط یه کار کوچیک، مثلاً ۲۵ دقیقه، هم کافیه.",
    "down": "ناراحتم که حالت خوب نیست 💛 اگر دوست داشتی با یه آدم مورد اعتماد حرف بزن. من هم اینجام، هر وقت خواستی برگرد.",
    "off": "باشه عزیزم، دیگه از این پیام‌ها نمی‌فرستم. هر وقت خواستی من اینجام 🌷",
}


def days() -> int:
    import bot_core as core
    try:
        return max(1, min(60, int(core.get_setting("nudge_days", "3"))))
    except ValueError:
        return 3


def next_days() -> int:
    import bot_core as core
    n = next((d for d in DAY_CHOICES if d > days()), DAY_CHOICES[0])
    core.set_setting("nudge_days", str(n))
    return n


def _load(uid) -> dict:
    import bot_core as core
    try:
        return json.loads(core.get_setting(f"nudge:{uid}", "") or "{}")
    except ValueError:
        return {}


def _save(uid, state: dict):
    import bot_core as core
    core.set_setting(f"nudge:{uid}", json.dumps(state))


def _day(text) -> "date | None":
    try:
        return datetime.strptime(str(text)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def due(state: dict, last_active: date, today: date, every: int) -> bool:
    silent = (today - last_active).days
    if state.get("off") or silent < every or silent > MAX_SILENT_DAYS:
        return False
    sent = _day(state.get("sent", ""))
    if not sent or last_active > sent:       # بعد از پیام قبلی فعال شده: شمارش از نو
        return True
    return state.get("count", 0) < MAX_PER_STREAK and (today - sent).days >= every


def keyboard():
    b = types.InlineKeyboardButton
    kb = types.InlineKeyboardMarkup()
    kb.row(b("😊 خوبم", callback_data="nudge:fine"), b("📚 سرم شلوغه", callback_data="nudge:busy"))
    kb.row(b("😔 خیلی خوب نیستم", callback_data="nudge:down"))
    kb.row(b("🔕 دیگه نفرست", callback_data="nudge:off"))
    return kb


def tick(now=None) -> int:
    """از reminder_worker هر دقیقه صدا زده می‌شود. خروجی: تعداد پیام‌های فرستاده‌شده."""
    import bot_core as core
    now = now or core.now()
    if core.get_setting("smart_nudge", "0") != "1" or now.hour not in HOURS:
        return 0
    today, every, sent = now.date(), days(), 0
    rows = core.db_exec(
        "SELECT u.user_id, u.last_seen, u.created_at, "
        "(SELECT MAX(report_date) FROM reports r WHERE r.user_id=u.user_id AND r.report_date<=?) AS last_report "
        "FROM users u WHERE COALESCE(u.is_banned,0)=0 AND COALESCE(u.reminders_enabled,0)=1",
        (today.isoformat(),), fetchall=True) or []
    for r in rows:
        if sent >= PER_TICK:
            break
        uid = int(r["user_id"])
        seen = [d for d in (_day(r["last_seen"]), _day(r["last_report"]), _day(r["created_at"])) if d]
        if not seen or core.is_staff(uid) or not core.is_allowed(uid):
            continue
        state, last_active = _load(uid), max(seen)
        if not due(state, last_active, today, every):
            continue
        if not core.is_member_of_required_channel(uid)[0]:
            continue
        prev = _day(state.get("sent", ""))
        count = 0 if not prev or last_active > prev else state.get("count", 0)
        # قبل از ارسال ثبت می‌شود تا کاربری که ربات را بلاک کرده هر دقیقه تکرار نشود
        _save(uid, {"sent": today.isoformat(), "count": count + 1})
        try:
            core.bot.send_message(uid, random.choice(TEXTS), reply_markup=keyboard())
            sent += 1
        except Exception as e:
            print(f"[nudge] {uid}: {e!r}")
        time.sleep(0.05)
    return sent


def register(bot):
    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("nudge:"))
    def on_answer(call):
        try:
            import bot_core as core
            uid, key = call.from_user.id, call.data.split(":", 1)[1]
            if key not in REPLIES:
                return
            core.touch_user(uid)
            if key == "off":
                _save(uid, {**_load(uid), "off": 1})
            bot.answer_callback_query(call.id)
            bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            bot.send_message(call.message.chat.id, REPLIES[key])
        except Exception as e:
            print(f"[nudge] callback: {e!r}")
