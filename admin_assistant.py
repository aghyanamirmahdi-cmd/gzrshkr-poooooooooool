# -*- coding: utf-8 -*-
"""گفت‌وگو و دستورهای کلامی ادمین در پیوی و گروه.

- فهم جمله: admin_nlu (بدون سرویس بیرونی).
- هر کاری که چیزی را تغییر دهد یا به کسی پیام بفرستد، اول تأیید می‌خواهد.
- ادمین کمکی فقط دستورهای بخش‌های خودش را می‌تواند بدهد (staff.py).
- اطلاعات کاربران هیچ‌وقت در گروه نمایش داده نمی‌شود؛ به پیوی ادمین می‌رود.
"""
import html
import re
import secrets
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

from telebot import types

import admin_nlu as nlu
import bot_core as core
import smart_chat
import staff

TTL = 5 * 60              # تأیید و سؤالِ تکمیلی
CONTEXT_TTL = 10 * 60     # «همینو»
_confirms = {}            # token -> dict
_waiting = {}             # (chat_id, admin_id) -> (cmd, need, ts)
_last = {}                # (chat_id, admin_id) -> (target_id, ts)
_me = None

SECTION = {
    "ban": "bans", "unban": "bans", "unban_all": "bans", "list_banned": "bans", "autoban": "bans",
    "autoban_status": "bans", "set_ban_days": "bans", "set_ban_after": "bans",
    "delete": "users", "user_info": "users", "users_list": "users", "allow": "users", "disallow": "users",
    "vip": "membership", "broadcast": "broadcast", "message_user": "broadcast", "remind_missing": "broadcast",
    "stats": "stats", "today_summary": "stats", "who_missing": "stats",
    "export": "backup", "set_window": "settings", "set_backup": "settings", "smart_toggle": "settings",
    "tone": "groups", "add_group": "groups", "remove_group": "groups", "group_stats": "groups", "report_now": "groups",
}
TARGETED = ("ban", "unban", "delete", "user_info", "allow", "disallow", "vip", "message_user")

HELP = """🤖 <b>می‌تونی معمولی باهام حرف بزنی</b>

👤 «اطلاعات علی رضایی رو بده»
⛔ «۱۲۳۴۵۶ رو ۳ روز محروم کن» / «آزادش کن» / «همه محرومها رو آزاد کن»
💎 «به علی ۳۰ روز vip بده» / «۱۲۳۴۵۶ رو مجاز کن»
📣 «به همه بگو: کلاس فردا لغو شد» / «به علی پیام بده: سلام»
📊 «آمار ربات» / «کیا امروز گزارش ندادن؟» / «به اونایی که گزارش ندادن یادآوری کن»
⚙️ «مدت محرومیت رو ۵ روز کن» / «محرومیت خودکار رو خاموش کن» / «اکسل بده»
🏫 در گروه: «ربات این گروه رو ثبت کن» / «ربات گزارش امروز رو بفرست»

🎭 «سرور بی‌ادب شو» / «باادب شو» (کل گروه) / «با علی بی‌ادب باش» / ریپلای: «سرور با این مودب باش» / «لحن علی رو آزاد کن»
🔇 در گروه: «سرور خاموش» / «سرور روشن»

در گروه اول جمله بنویس «ربات» یا «سرور»؛ برای یک نفر روی پیامش ریپلای کن: «ربات محرومش کن».
هر تغییری اول ازت تأیید می‌گیره."""


def enabled() -> bool:
    return core.get_setting("smart_admin_cmd", "1") == "1"


def allowed(uid: int, section: str) -> bool:
    return staff.is_owner(uid) or section in staff.perms_of(uid)


def _identity(bot):
    global _me
    if _me is None:
        me = bot.get_me()
        _me = (me.id, (me.username or "").lower())
    return _me


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def _full(row) -> str:
    full = f"{row['first_name'] or ''} {row['last_name'] or ''}".strip()
    return _esc(full or core.user_display_name(row))


def _name(uid: int) -> str:
    row = core.get_user(uid)
    return f"{_full(row)} (<code>{uid}</code>)" if row else f"<code>{uid}</code>"


def _dm(uid: int, text: str) -> bool:
    try:
        core.bot.send_message(uid, text)
        return True
    except Exception:
        return False


class Ctx:
    def __init__(self, bot, message):
        self.bot, self.message = bot, message
        self.uid, self.chat = message.from_user.id, message.chat.id
        self.group = message.chat.type in ("group", "supergroup")
        self.key = (self.chat, self.uid)

    def say(self, text, kb=None):
        self.bot.send_message(self.chat, text, reply_markup=kb, reply_to_message_id=self.message.message_id)

    def private_shim(self):
        """پیامی که انگار در پیوی ادمین آمده؛ برای توابع پنل."""
        return SimpleNamespace(chat=SimpleNamespace(id=self.uid, type="private"), from_user=self.message.from_user,
                               text=self.message.text, message_id=self.message.message_id)

    def moved(self):
        if self.group:
            self.say("📩 برای حفظ اطلاعات، توی پیوی برات فرستادم.")


# ------------------------------------------------------------------ تأیید
def confirm(ctx: Ctx, cmd_name: str, question: str, action):
    now = time.time()
    for tok, c in list(_confirms.items()):
        if now - c["ts"] > TTL or c["key"] == ctx.key:       # فقط آخرین درخواست معتبر است
            _confirms.pop(tok, None)
    tok = secrets.token_hex(5)
    _confirms[tok] = {"key": ctx.key, "intent": cmd_name, "action": action, "ts": now}
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("✅ انجام بده", callback_data=f"nl:ok:{tok}"),
           types.InlineKeyboardButton("❌ نه", callback_data=f"nl:no:{tok}"))
    ctx.say(question, kb)


def run_confirmed(tok: str, uid: int, yes: bool):
    """(متن نتیجه، پایان‌یافته؟). فقط همان ادمین، فقط یک بار، با بررسی دوباره‌ی دسترسی."""
    c = _confirms.get(tok)
    if not c or time.time() - c["ts"] > TTL:
        return "این درخواست منقضی شده؛ دوباره بگو.", True
    if c["key"][1] != uid:
        return "⛔ این درخواست مال تو نیست.", False
    if _confirms.pop(tok, None) is None:
        return "در حال انجام است.", False
    if not yes:
        return "باشه، ولش کردیم.", True
    if not allowed(uid, SECTION[c["intent"]]):
        return "⛔ دیگه به این بخش دسترسی نداری.", True
    try:
        result = c["action"]()
        core.audit(uid, "nl_command", None, c["intent"])
        return result, True
    except Exception as e:
        return core.user_error(e), True


# ------------------------------------------------------------------ پیدا کردن کاربر
def find_users(query: str) -> list:
    q = query.strip()
    rows = core.search_users(q, limit=6)
    if not rows:
        rows = core.db_exec(
            "SELECT * FROM users WHERE TRIM(COALESCE(first_name,'')||' '||COALESCE(last_name,'')) LIKE ? "
            "OR display_nickname LIKE ? LIMIT 6", (f"%{q}%", f"%{q}%"), fetchall=True) or []
    if not rows and q.endswith("و") and len(q) > 2:          # «علیو محروم کن»
        return find_users(q[:-1])
    return list(rows)


def _reply_target(ctx: Ctx):
    reply = getattr(ctx.message, "reply_to_message", None)
    if not reply or getattr(reply, "forum_topic_created", None):
        return None
    forwarded = getattr(reply, "forward_from", None)
    if forwarded and not forwarded.is_bot:
        return forwarded.id
    user = getattr(reply, "from_user", None)
    if user and user.is_bot:                                  # کارت کاربر
        m = re.search(r"🆔\s*(\d{5,})", getattr(reply, "text", "") or "")
        return int(m.group(1)) if m else None
    if ctx.group and user and user.id != ctx.uid:
        return user.id
    return None


def resolve(ctx: Ctx, cmd):
    """لیست آیدی‌ها؛ None یعنی خودش سؤال/خطا را فرستاده است."""
    replied = _reply_target(ctx)
    if cmd.ids:
        return cmd.ids
    query = cmd.username or cmd.name
    if query:
        rows = find_users(query)
        if cmd.username:
            exact = [r for r in rows if (r["username"] or "").lower() == cmd.username.lower()]
            rows = exact or rows
        if len(rows) == 1:
            return [int(rows[0]["user_id"])]
        if rows:
            _waiting[ctx.key] = (cmd, "target", time.time())
            lines = "\n".join(f"• {_full(r)} — <code>{r['user_id']}</code>" for r in rows)
            if ctx.group:
                ctx.say("چند نفر با این اسم هستند. روی پیام خودش ریپلای کن یا آیدی عددی‌اش را بده.")
                _dm(ctx.uid, f"🔎 «{_esc(query)}»:\n{lines}")
            else:
                ctx.say(f"کدوم «{_esc(query)}»؟ آیدی‌اش را بفرست:\n{lines}")
            return None
        if not replied:
            _waiting[ctx.key] = (cmd, "target", time.time())
            ctx.say(f"کاربری با «{_esc(query)}» پیدا نکردم. آیدی عددی یا @یوزرنیم‌اش را بفرست.")
            return None
    if replied:
        return [replied]
    last = _last.get(ctx.key)
    if cmd.pronoun and last and time.time() - last[1] < CONTEXT_TTL:
        return [last[0]]
    _waiting[ctx.key] = (cmd, "target", time.time())
    ctx.say("کیو می‌گی؟ اسم، @یوزرنیم یا آیدیشو بگو" + (" (رو همین پیام ریپلای کن)." if ctx.group else "."))
    return None


def _need(ctx, cmd, need, question):
    _waiting[ctx.key] = (cmd, need, time.time())
    ctx.say(question + (" (روی همین پیام ریپلای کن)" if ctx.group else ""))


# ------------------------------------------------------------------ کارهای کاربری
def _do_targeted(ctx: Ctx, cmd):
    ids = resolve(ctx, cmd)
    if ids is None:
        return
    kind = cmd.intent
    if kind != "allow":                                       # مجاز کردن قبل از استارت هم ممکن است
        unknown = [i for i in ids if not core.user_exists(i)]
        if unknown:
            ctx.say(f"<code>{unknown[0]}</code> هنوز ربات را استارت نکرده.")
            return
    _last[ctx.key] = (ids[0], time.time())
    who = "، ".join(_name(i) for i in ids)
    admin = ctx.uid

    if kind in ("ban", "delete") and any(core.is_staff(i) for i in ids):
        ctx.say("ادمین‌ها را نمی‌شود محروم یا حذف کرد.")
        return

    if kind == "user_info":
        for i in ids[:3]:
            row = core.get_user(i)
            day = core.period_aggregate(i, core.today_str(), core.today_str())
            week = core.period_aggregate(i, (core.today() - timedelta(days=6)).isoformat(), core.today_str())
            extra = (f"\n\n📚 امروز: {core.fmt_num(day['study_hours'])} ساعت، {day['tests_count']} تست"
                     f"\n🗓 ۷ روز اخیر: {core.fmt_num(week['study_hours'])} ساعت، {week['tests_count']} تست"
                     f"\n🔥 استریک: {core.calc_streak(i)}")
            core.bot.send_message(ctx.uid, core.user_card_text(row) + extra, reply_markup=core.user_card_kb(row))
        ctx.moved()

    elif kind == "delete":                                    # صفحه‌ی تأیید خود پنل
        core.bot.send_message(ctx.uid, core.delete_confirm_text(core.get_user(ids[0])),
                              reply_markup=core.delete_confirm_kb(ids[0]))
        ctx.moved()

    elif kind == "ban":
        days = core.get_auto_ban_days() if cmd.days is None else cmd.days
        if days > 3650:
            days = 0
        already = [i for i in ids if core.is_banned(i)]
        if already:
            ctx.say(f"{_name(already[0])} همین الان محروم است.")
            return

        def act():
            until = (core.today() + timedelta(days=days)).isoformat() if days else ""
            for i in ids:
                if core.is_staff(i):
                    continue
                core.set_user_ban(i, True, reason="محرومیت توسط ادمین", banned_by=admin, banned_until=until)
                _dm(i, "⛔ <b>دسترسی شما متوقف شد</b>" +
                    (f"\n\nپایان محرومیت: <b>{core.to_jalali_str(until)}</b>" if until else ""))
            return f"⛔ محروم شد: {who}"
        confirm(ctx, kind, f"{who} رو از ربات <b>محروم</b> کنم؟\nمدت: <b>{f'{days} روز' if days else 'دائمی'}</b>", act)

    elif kind == "unban":
        banned = [i for i in ids if core.is_banned(i)]
        if not banned:
            ctx.say(f"{who} الان محروم نیست.")
            return

        def act():
            for i in banned:
                core.set_user_ban(i, False, banned_by=admin)
                _dm(i, "✅ محرومیت شما برداشته شد.")
            return f"🔓 آزاد شد: {who}"
        confirm(ctx, kind, f"محرومیت {who} رو بردارم؟", act)

    elif kind == "allow":
        def act():
            core.add_allowed_users(ids, admin)
            return f"✅ به کاربران مجاز اضافه شد: {who}"
        confirm(ctx, kind, f"{who} رو به کاربرای <b>مجاز</b> اضافه کنم؟", act)

    elif kind == "disallow":
        def act():
            core.remove_allowed_users(ids, admin)
            return f"✅ از فهرست کاربران مجاز حذف شد: {who}"
        confirm(ctx, kind, f"{who} رو از کاربرای مجاز حذف کنم؟", act)

    elif kind == "vip":
        if cmd.days is None:
            _need(ctx, cmd, "days", f"چند روز VIP به {who} بدهم؟ (عدد، یا «نامحدود»)")
            return
        days = min(cmd.days, 3650)

        def act():
            failed = 0
            for i in ids:
                until = core.apply_vip(i, days, admin)
                failed += 0 if core.notify_user_vip(i, until) else 1
            return f"💎 VIP ثبت شد: {who}" + (f"\n⚠️ پیام به {failed} نفر نرسید." if failed else "")
        confirm(ctx, kind, f"به {who} <b>VIP</b> بدم؟\nمدت: <b>{f'{days} روز' if days else 'نامحدود'}</b>", act)

    elif kind == "message_user":
        if not cmd.body:
            _need(ctx, cmd, "body", f"چه پیامی برای {who} بفرستم؟")
            return
        body = _esc(cmd.body)

        def act():
            ok = sum(_dm(i, "📩 <b>پیام ادمین</b>\n\n" + body) for i in ids)
            return f"📨 ارسال شد ({ok} از {len(ids)})."
        confirm(ctx, kind, f"این پیامو برای {who} بفرستم؟\n\n{body}", act)


# ------------------------------------------------------------------ لحن
def set_my_tone(uid: int, tone: str) -> str:
    """کاربر برای خودش («با من بی‌ادب باش»). قفل ادمین محترم است."""
    if not core.set_personal_tone(uid, "" if tone == "free" else tone):
        return "🔒 ادمین لحن تو را قفل کرده و قابل تغییر نیست."
    return {"rude": "باشه، خودت خواستی 😈", "polite": "باشه، از این به بعد مودب حرف می‌زنم 🙂",
            "free": "لحنت برگشت به لحن گروه 👌"}[tone]


def _do_tone(ctx: Ctx, cmd):
    tone = cmd.value
    reply = _reply_target(ctx)
    where = cmd.body
    if not where:                       # «بی‌ادب شو»: روی ریپلایِ یک نفر یعنی همان نفر، وگرنه گروه/خودم
        where = "person" if reply else ("group" if ctx.group else "me")
    if where == "me":
        ctx.say(set_my_tone(ctx.uid, tone))
        return
    if not allowed(ctx.uid, SECTION["tone"]):
        ctx.say("⛔ به این بخش دسترسی نداری.")
        return
    label = core.SCOLD_TONES.get(tone, "")
    if where == "group":
        if not ctx.group:
            text, kb = core.tone_view(None)
            core.bot.send_message(ctx.chat, text, reply_markup=kb)
        elif not core.is_study_group(ctx.chat):
            ctx.say("این گروه ثبت نشده. اول بگو «سرور این گروه رو ثبت کن».")
        elif tone == "free":
            ctx.say("لحن گروه «باادب» یا «بی‌ادب» است؛ «آزاد» فقط برای یک نفر معنی دارد.")
        else:
            core.set_group_tone(ctx.chat, tone)
            core.audit(ctx.uid, "tone_group", None, f"{ctx.chat}:{tone}")
            ctx.say(f"🎭 لحن من در این گروه: <b>{label}</b>")
        return
    ids = resolve(ctx, cmd)
    if ids is None:
        return
    _last[ctx.key] = (ids[0], time.time())
    for i in ids:
        core.set_personal_tone(i, "" if tone == "free" else tone, by_admin=True)
        core.audit(ctx.uid, "tone_lock", i, tone)
    who = "، ".join(_name(i) for i in ids) if not ctx.group else "، ".join(
        _full(core.get_user(i)) if core.get_user(i) else "این کاربر" for i in ids)
    ctx.say(f"🎭 لحن {who} آزاد شد (انتخاب با خودش)." if tone == "free"
            else f"🎭 از این به بعد لحن من با {who}: <b>{label}</b>")


# ------------------------------------------------------------------ گزارش امروز
def _members(ctx: Ctx) -> list:
    if ctx.group and core.is_study_group(ctx.chat):
        ids = core.study_group_member_ids(ctx.chat)
    else:
        ids = [int(r["user_id"]) for r in core.db_exec("SELECT user_id FROM users", fetchall=True) or []]
    return [i for i in ids if core.is_allowed(i) and not core.is_banned(i) and not core.is_staff(i)]


def _missing(ctx: Ctx):
    members = _members(ctx)
    done = {int(r["user_id"]) for r in core.db_exec(
        "SELECT user_id FROM reports WHERE report_date=?", (core.today_str(),), fetchall=True) or []}
    return members, [i for i in members if i not in done]


# ------------------------------------------------------------------ اجرای دستور
def execute(ctx: Ctx, cmd):
    kind = cmd.intent
    if kind == "negated":
        _waiting.pop(ctx.key, None)
        for tok, c in list(_confirms.items()):
            if c["key"] == ctx.key:
                _confirms.pop(tok, None)
        ctx.say("باشه، کاری نمی‌کنم.")
        return
    if kind == "help":
        ctx.say(HELP)
        return
    if kind == "panel":
        core.bot.send_message(ctx.uid, "🛠 پنل ادمین:", reply_markup=core.admin_kb())
        ctx.moved()
        return
    if kind == "use_button":
        ctx.say({"backup": "برای بک‌آپ دستور /backupnow را بزن.",
                 "ban_all": "محروم کردن همه را انجام نمی‌دهم."}.get(
            cmd.value, "ریست، بازیابی و پاک‌سازی گروهی خطرناک‌اند؛ فقط با دکمه‌های پنل انجام می‌شوند."))
        return
    if kind == "tone":                      # بی‌خطر و برگشت‌پذیر؛ تأیید نمی‌خواهد
        _do_tone(ctx, cmd)
        return
    if not allowed(ctx.uid, SECTION[kind]):
        ctx.say("⛔ به این بخش دسترسی نداری.")
        return
    if kind in TARGETED:
        _do_targeted(ctx, cmd)
        return

    admin, chat = ctx.uid, ctx.chat
    if kind == "unban_all":
        n = core.banned_total()
        if not n:
            ctx.say("الان کسی محروم نیست.")
            return
        confirm(ctx, kind, f"⚠️ همه‌ی <b>{n}</b> کاربر محروم رو آزاد کنم؟",
                lambda: f"🔓 {core.unban_all_users(admin)} نفر آزاد شدند.")
    elif kind == "list_banned":
        core.show_banned_users_page(ctx.uid, 0)
        ctx.moved()
    elif kind == "autoban_status":
        ctx.say(core.autoban_rule_text())
    elif kind == "autoban":
        on = cmd.value == "on"

        def act():
            core.set_setting("autoban_enabled", "1" if on else "0")
            return core.autoban_rule_text()
        confirm(ctx, kind, f"محرومیت خودکار <b>{'روشن' if on else 'خاموش'}</b> شود؟", act)
    elif kind in ("set_ban_days", "set_ban_after"):
        key, label = (("auto_ban_days", "مدت محرومیت خودکار") if kind == "set_ban_days"
                      else ("autoban_after_days", "تعداد روزِ بدون گزارش تا محرومیت"))
        if cmd.days is None or not 1 <= cmd.days <= 365:
            _need(ctx, cmd, "days", f"{label} چند روز باشد؟ (۱ تا ۳۶۵)")
            return
        days = cmd.days

        def act():
            core.set_setting(key, str(days))
            if kind == "set_ban_days" and core.temp_banned_rows():
                kb = types.InlineKeyboardMarkup()
                kb.row(types.InlineKeyboardButton("🔄 اعمال روی محرومان فعلی", callback_data=f"bdur:apply:{days}"))
                kb.row(types.InlineKeyboardButton("🔒 فقط برای محرومیت‌های جدید", callback_data="bdur:keep:0"))
                core.bot.send_message(admin, "مدت جدید روی محرومان فعلی هم اعمال شود؟", reply_markup=kb)
            return "✅ ذخیره شد.\n" + core.autoban_rule_text()
        confirm(ctx, kind, f"{label} = <b>{days}</b> روز؟", act)
    elif kind == "set_window":
        back, ahead = cmd.days, cmd.number2
        if back is None or back > 60 or ahead > 60:
            ctx.say("دو عدد بین ۰ تا ۶۰ بگو؛ مثلاً «بازه گزارش رو ۷ روز قبل و ۰ روز بعد کن».")
            return

        def act():
            core.set_setting("report_back_days", str(back))
            core.set_setting("report_ahead_days", str(ahead))
            return "✅ بازه‌ی ثبت گزارش ذخیره شد."
        confirm(ctx, kind, f"ثبت گزارش برای <b>{back}</b> روز گذشته و <b>{ahead}</b> روز آینده؟", act)
    elif kind == "set_backup":
        minutes = cmd.minutes
        if minutes and not core.MIN_BACKUP_INTERVAL_MIN <= minutes <= core.MAX_BACKUP_INTERVAL_MIN:
            ctx.say(f"فاصله‌ی بک‌آپ باید بین {core.MIN_BACKUP_INTERVAL_MIN} دقیقه تا ۳۰ روز باشد.")
            return
        label = core.format_backup_interval(minutes) if minutes else "خاموش"

        def act():
            core.set_setting("backup_interval_minutes", str(minutes))
            core.set_setting("last_backup_ts", str(int(time.time())))
            return f"✅ بک‌آپ خودکار: {label}"
        confirm(ctx, kind, f"بک‌آپ خودکار <b>{label}</b> شود؟", act)
    elif kind == "smart_toggle":
        where, on = cmd.body, cmd.value == "on"
        label = f"پاسخ‌گوی هوشمند {'پیوی' if where == 'pv' else 'گروه'} {'روشن' if on else 'خاموش'}"

        def act():
            core.set_setting(f"smart_{where}", "1" if on else "0")
            return f"✅ {label} شد."
        confirm(ctx, kind, f"{label} بشه؟", act)
    elif kind == "broadcast":
        shim = ctx.private_shim()
        if not cmd.body:
            core.start_broadcast_flow(shim)
        else:                                                 # همان پیش‌نمایش و دکمه‌ی تأیید پنل
            body = _esc(cmd.body)
            core.set_state(admin, "broadcast_confirm", {"html": body})
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("✅ ارسال به همه", callback_data="cast:ok"),
                   types.InlineKeyboardButton("❌ انصراف", callback_data="cast:no"))
            core.bot.send_message(admin, body)
            core.bot.send_message(admin, "☝️ این پیام برای همه ارسال شود؟", reply_markup=kb)
        ctx.moved()
    elif kind == "stats":
        core.show_global_stats(ctx.private_shim())
        ctx.moved()
    elif kind == "today_summary":
        members, missing = _missing(ctx)
        ctx.say(f"📊 امروز <b>{len(members) - len(missing)}</b> از <b>{len(members)}</b> نفر گزارش داده‌اند.")
    elif kind == "who_missing":
        members, missing = _missing(ctx)
        if not missing:
            ctx.say("🎉 همه گزارش امروز را داده‌اند." if members else "هنوز عضوی برای بررسی نیست.")
            return
        more = f"\n… و {len(missing) - 40} نفر دیگر" if len(missing) > 40 else ""
        core.bot.send_message(admin, f"⏳ بدون گزارش امروز ({len(missing)} از {len(members)}):\n"
                              + "\n".join("• " + _name(i) for i in missing[:40]) + more)
        ctx.moved()
    elif kind == "remind_missing":
        _, missing = _missing(ctx)
        if not missing:
            ctx.say("همه گزارش امروز را داده‌اند 🎉")
            return

        def act():
            def job():
                ok = 0
                for i in missing:
                    if not core.report_exists_today(i):
                        ok += _dm(i, "🌱 گزارش امروزت هنوز ثبت نشده؛ «📚 ثبت/ویرایش گزارش» را بزن.")
                        time.sleep(0.05)
                _dm(admin, f"✅ یادآوری برای {ok} نفر ارسال شد.")
            threading.Thread(target=job, daemon=True).start()
            return "⏳ در حال ارسال یادآوری…"
        confirm(ctx, kind, f"به <b>{len(missing)}</b> نفری که امروز گزارش نداده‌اند یادآوری بفرستم؟", act)
    elif kind == "export":
        core.export_excel(ctx.private_shim())
        ctx.moved()
    elif kind in ("add_group", "remove_group", "group_stats"):
        if not ctx.group:
            ctx.say("این را داخل خود گروه بگو: «ربات …»")
            return
        if kind == "add_group":
            def act():
                title = ctx.message.chat.title or ""
                core.add_study_group(chat, title, admin)
                core.register_group(chat, title, admin)
                threading.Thread(target=core.refresh_study_group_members, args=(chat,), daemon=True).start()
                return "✅ این گروه به‌عنوان گروه مطالعاتی ثبت شد."
            confirm(ctx, kind, "این گروه رو به‌عنوان <b>گروه مطالعاتی</b> ثبت کنم؟", act)
        elif not core.is_study_group(chat):
            ctx.say("این گروه ثبت نشده. بگو «ربات این گروه رو ثبت کن».")
        elif kind == "remove_group":
            def act():
                core.remove_study_group(chat)
                return "✅ گروه از گروه‌های مطالعاتی حذف شد."
            confirm(ctx, kind, "این گروه رو از گروه‌های مطالعاتی حذف کنم؟", act)
        else:
            for part in core.daily_leaderboard_text(chat_id=chat):
                ctx.say(part)
    elif kind == "report_now":
        only = chat if ctx.group else None
        if ctx.group and not core.is_study_group(chat):
            ctx.say("این گروه ثبت نشده.")
            return
        if not core.get_study_groups():
            ctx.say("هنوز گروه مطالعاتی ثبت نشده.")
            return

        def act():
            threading.Thread(target=core.send_daily_report_summary, args=(only,), daemon=True).start()
            return "⏳ گزارش‌کار امروز در حال ارسال است."
        confirm(ctx, kind, "گزارش‌کار امروز همین الان در "
                + ("این گروه" if only else "همه‌ی گروه‌ها") + " ارسال شود؟", act)


# ------------------------------------------------------------------ گفت‌وگو
def _small_talk(ctx: Ctx, kind: str):
    name = _esc(ctx.message.from_user.first_name or "")
    status = ""
    if allowed(ctx.uid, "stats"):
        members, missing = _missing(ctx)
        if members:
            status = f"\nامروز {len(members) - len(missing)} از {len(members)} نفر گزارش داده‌اند."
    if core.base_tone(ctx.uid, ctx.chat if ctx.group else None) == "rude":
        ctx.say({"hello": f"علیک {name} 😏{status}\nزود بگو چی می‌خوای.",
                 "how": f"خوبم، به لطف تو که نیست 😒{status}",
                 "thanks": "خب حالا، لوس نشو 😏",
                 "who": "همونی که همه‌ی کاراتو گردنش می‌ندازی 😈"}[kind])
        return
    ctx.say({"hello": f"سلام {name} 🌷{status}\nچی کار کنم برات؟ (بپرس «چی بلدی»)",
             "how": f"قربونت {name}، خوبم 😄 تو چطوری؟{status}",
             "thanks": "فدات 🌷 کاری بود صدام کن.",
             "who": "دستیار همین رباتم؛ می‌تونی معمولی بهم بگی چه کار کنم. بپرس «چی بلدی»."}[kind])


def _continue(ctx: Ctx, text: str) -> bool:
    """جواب سؤال تکمیلی («کدوم کاربر؟»، «چند روز؟»)."""
    item = _waiting.pop(ctx.key, None)
    if not item or time.time() - item[2] > TTL:
        return False
    cmd, need, _ = item
    if nlu.yes_no(text) is False:
        ctx.say("باشه، بی‌خیالش.")
        return True
    t = nlu.normalize(text)
    t = nlu.strip_call(t)
    if need == "body":
        cmd.body = text.strip()
    elif need == "days":
        days = nlu._days(t)
        if days is None and re.fullmatch(r"\d{1,4}", t):
            days = int(t)
        if days is None:
            return False
        cmd.days = days
    else:
        if len(t.split()) > 4:
            return False
        answer = nlu._target(nlu.Cmd(cmd.intent), t)
        if not (answer.ids or answer.username or answer.name):
            return False
        cmd.ids, cmd.username, cmd.name, cmd.pronoun = answer.ids, answer.username, answer.name, False
    execute(ctx, cmd)
    return True


def _member_tone(bot, message, text: str) -> bool:
    """عضو عادی فقط لحنِ خودش را عوض می‌کند. در گروه باید ربات را صدا زده باشد."""
    cmd = nlu.parse(text)
    if not cmd or cmd.intent != "tone" or cmd.body not in ("me", "") or smart_chat.crisis_reply(text):
        return False
    group = message.chat.type in ("group", "supergroup")
    reply = getattr(message, "reply_to_message", None)
    if group:
        me_id, username = _identity(bot)
        to_bot = bool(reply and reply.from_user and reply.from_user.id == me_id)
        named = nlu.called(nlu.normalize(text)) or (bool(username) and f"@{username}" in text.lower())
        if not (to_bot or named) or (reply and not to_bot) or not core.is_study_group(message.chat.id):
            return False
    # «بی‌ادب شو» بدون «با من» در گروه یعنی کل گروه؛ آن فقط کار ادمین است
    if group and cmd.body != "me":
        return False
    if not core.smart_on("group" if group else "pv") or (not group and not core.access_gate(message)):
        return False
    bot.send_message(message.chat.id, set_my_tone(message.from_user.id, cmd.value),
                     reply_to_message_id=message.message_id)
    return True


def handle(bot, message) -> bool:
    """True یعنی پیام را برداشتیم. برای غیرادمین، پیام فوروارد و گپ معمولی گروه همیشه False."""
    try:
        user, text = message.from_user, (message.text or "").strip()
        if user and text and not text.startswith("/") and not getattr(message, "forward_date", None) \
                and not core.is_staff(user.id) and _member_tone(bot, message, text):
            return True
        if (not user or not text or text.startswith("/") or getattr(message, "forward_date", None)
                or not core.is_staff(user.id) or not enabled() or smart_chat.crisis_reply(text)):
            return False
        ctx = Ctx(bot, message)
        clean, named, to_bot = text, False, False
        if ctx.group:
            me_id, username = _identity(bot)
            mentioned = bool(username) and f"@{username}" in text.lower()
            if mentioned:
                clean = re.sub(f"@{re.escape(username)}", " ", text, flags=re.I).strip()
            t = nlu.normalize(clean)
            named = mentioned or nlu.called(t)
            reply = getattr(message, "reply_to_message", None)
            to_bot = bool(reply and reply.from_user and reply.from_user.id == me_id)
            addressed = named or to_bot
        else:
            addressed = True

        answer = nlu.yes_no(clean)
        if answer is not None and addressed:
            tok = next((k for k, c in _confirms.items() if c["key"] == ctx.key and time.time() - c["ts"] <= TTL), None)
            if tok:
                ctx.say(run_confirmed(tok, ctx.uid, answer)[0])
                return True

        cmd = nlu.parse(clean)
        if cmd and (addressed or (ctx.group and re.search(r"(?<!\w)ربات(?!\w)", clean))):
            _waiting.pop(ctx.key, None)
            execute(ctx, cmd)
            return True
        if addressed and _continue(ctx, clean):
            return True

        rude = core.base_tone(ctx.uid, ctx.chat if ctx.group else None) == "rude"
        key = (ctx.chat, ctx.uid)
        # گپ با ادمین: ادامه‌ی حرف قبلی و موضوع‌های مشخص (جوک، حال بد، …) قبل از احوال‌پرسیِ آماری
        if addressed and smart_chat.can_reply(clean, key):
            kind = smart_chat._intent(smart_chat.norm(clean), clean)
            if kind not in (None, "greet", "how", "thanks", "who", "outside"):
                ctx.say(smart_chat.private_reply(clean, core.SUPPORT_USERNAME, rude, key=key))
                return True
            if kind is None:
                ctx.say(smart_chat.private_reply(clean, core.SUPPORT_USERNAME, rude, key=key))
                return True
        if ctx.group and not addressed and not getattr(message, "reply_to_message", None):
            follow = smart_chat.chatter.follow_up(key, smart_chat.canon(smart_chat.norm(clean)), rude)
            if follow:                      # جوابِ سؤال خودِ ربات، بدون صدا زدن دوباره
                ctx.say(follow)
                return True
        talk = nlu.small_talk(clean)
        if talk and (not ctx.group or named):
            _small_talk(ctx, talk)
            smart_chat.chatter.remember(key, "greet" if talk in ("hello", "how") else talk)
            return True
        if not ctx.group and smart_chat.data_query(clean):
            own = core.smart_stats_answer(ctx.uid, clean)
            if own:
                ctx.say(own)
                return True
        # نفهمیدیم: اگر پاسخ‌گوی ادمین روشن است، همان گفت‌وگوی عادی ادامه می‌دهد
        if ctx.group:
            if not named or core.get_setting("smart_admin_group", "0") == "1":
                return False
        else:
            core.log_parse_miss(text)
            if core.smart_pv_for(ctx.uid) and smart_chat.understood(text):
                return False
        ctx.say("متوجه نشدم 🤔 مثلاً بگو «آمار ربات» یا «کیا گزارش ندادن»؛ همه‌ی مثال‌ها: «چی بلدی»")
        return True
    except Exception as e:
        core.user_error(e)
        try:
            bot.send_message(message.chat.id, "❌ مشکلی پیش آمد. لطفاً دوباره تلاش کن.")
        except Exception:
            pass
        return True


def register(bot):
    @bot.callback_query_handler(func=lambda c: (c.data or "").startswith("nl:"))
    def cb_nl(call):
        try:
            _, verb, tok = call.data.split(":", 2)
            if not core.is_staff(call.from_user.id):
                bot.answer_callback_query(call.id, "⛔ فقط ادمین", show_alert=True)
                return
            text, done = run_confirmed(tok, call.from_user.id, verb == "ok")
            if not done:
                bot.answer_callback_query(call.id, text, show_alert=True)
                return
            bot.answer_callback_query(call.id)
            bot.edit_message_text(text, call.message.chat.id, call.message.message_id)
        except Exception as e:
            core.user_error(e)
