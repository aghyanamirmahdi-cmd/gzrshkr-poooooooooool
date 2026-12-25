# -*- coding: utf-8 -*-
"""اتصال مرکز آزمون به ربات (pyTelegramBotAPI): منو، دستور، اعلان نتیجه، آمار و سکه."""
import html
import threading
import time
from typing import Tuple

from . import config as cfg
from .catalog import chapter_label

EXAM_BTN_FALLBACK = "🧪 مرکز آزمون"


# ---------------------------------------------------------------------
# ابزارهای نمایش
# ---------------------------------------------------------------------
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa(n) -> str:
    return str(n).translate(_FA)


def fmt_duration(sec: int) -> str:
    sec = max(0, int(sec))
    return f"{fa(sec // 60)}:{fa(f'{sec % 60:02d}')}"


def webapp_url(result_id=None) -> str:
    base = cfg.WEBAPP_URL
    if not base:
        return ""
    if not base.endswith("/"):
        base += "/"
    return base + (f"?result={int(result_id)}" if result_id else "")


def _open_kb(types_mod, text: str, url: str):
    kb = types_mod.InlineKeyboardMarkup()
    kb.add(types_mod.InlineKeyboardButton(text, web_app=types_mod.WebAppInfo(url=url)))
    return kb


def intro_text(coins: bool = True) -> str:
    """پیام ورود به مرکز آزمون (مینی‌اپ و سایت)."""
    lines = ["🎓 <b>مرکز آزمون</b>",
             "<i>دانسته‌هایت را محک بزن، پیشرفتت را ببین.</i>",
             "",
             "<blockquote>📚 <b>علوم پایه و کنکور</b>، درس‌به‌درس و مبحث‌به‌مبحث</blockquote>",
             "<blockquote>📊 <b>کارنامه</b> با درصد و زمان پاسخ‌گویی</blockquote>",
             "<blockquote>💡 <b>پاسخ تشریحی</b> برای یادگیری از هر اشتباه</blockquote>"]
    if coins:
        lines.append("<blockquote>🪙 <b>سکه</b> به‌عنوان پاداش تلاشت</blockquote>")
    lines += ["", "⚠️ <b>برای ورود به مرکز آزمون، فیلترشکن را روشن کن.</b>",
              "", "آماده‌ای؟ اولین آزمونت را شروع کن 👇"]
    return "\n".join(lines)


# ---------------------------------------------------------------------
# دسترسی کاربر (همان قواعد ربات: ثبت‌نام، عدم محرومیت، VIP/دوره‌ی فعال)
# ---------------------------------------------------------------------
def default_access_check(uid: int) -> Tuple[bool, str]:
    import bot_core
    row = bot_core.db_exec("SELECT is_banned FROM users WHERE user_id=?", (uid,), fetchone=True)
    if not row:
        return False, "ابتدا در ربات /start را بزن تا حسابت ساخته شود."
    if row["is_banned"]:
        return False, "دسترسی حساب شما فعلاً مسدود است."
    if not bot_core.is_allowed(uid):
        return False, "دسترسی شما فعال نیست؛ برای فعال‌سازی به پشتیبانی پیام بده."
    if not bot_core.is_staff(uid) and not _in_channel(uid):
        return False, "اول عضو کانال اجباری ربات شو و دوباره مینی‌اپ را باز کن."
    return True, ""


_channel_cache: dict = {}


def _in_channel(uid: int) -> bool:
    """عضویت در کانال اجباری؛ نتیجه‌ی مثبت ۵ دقیقه کش می‌شود تا هر درخواست به API تلگرام نرود."""
    import bot_core
    now = time.time()
    if _channel_cache.get(uid, 0) > now:
        return True
    ok, _ = bot_core.is_member_of_required_channel(uid)
    if ok and bot_core.required_channel_id():
        _channel_cache[uid] = now + 300
    return ok


# ---------------------------------------------------------------------
# هوک پایان آزمون
# ---------------------------------------------------------------------
class BotHooks:
    def __init__(self, bot):
        self.bot = bot

    def on_report(self, r: dict) -> None:
        """گزارش اشکال سوال را برای ادمین‌ها می‌فرستد (در ترد جدا)."""
        from config import ADMIN_IDS
        text = (f"⚠️ <b>گزارش اشکال سوال</b>\nشناسه: <code>{r['question_id']}</code> • {chapter_label(r['chapter_no'])}\n"
                f"دلیل: {r['reason']}\nکاربر: <code>{r['user_id']}</code>\n\n{html.escape(r['text'][:800])}")

        from telebot import types
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("✏️ ویرایش / حذف سوال", callback_data=f"qe:v:{r['question_id']}"))

        def _send():
            for admin in ADMIN_IDS:
                try:
                    self.bot.send_message(admin, text, parse_mode="HTML", reply_markup=kb)
                except Exception as e:
                    print(f"[exam_center] report notify failed for {admin}: {e!r}")

        threading.Thread(target=_send, daemon=True).start()

    def on_finished(self, a: dict) -> None:
        """بعد از تصحیح، دقیقاً یک‌بار صدا زده می‌شود (خارج از قفل دیتابیس)."""
        import bot_core
        from telebot import types

        uid = a["user_id"]
        answered = a["correct_count"] + a["wrong_count"]

        # ۱) آمار ربات: تعداد تست حل‌شده در «رکورد تست» (آمار من / اهداف / مدال‌ها)
        if answered > 0:
            try:
                subject = ("آزمون: " + (a["title"] or "مرکز آزمون"))[:60]
                bot_core.add_test_record(uid, subject, answered)
            except Exception as e:
                print(f"[exam_center] add_test_record failed: {e!r}")

        # ۲) پاداش خودکار کیف پول (ادمین تعیین می‌کند؛ پیش‌فرض خاموش)
        wallet_added = 0
        if a["coins_awarded"] > 0 and not bot_core.IS_CHILD_BOT:
            try:
                import coins
                import wallet
                rates = coins.load(bot_core.conn, bot_core.db_lock)
                # اگر فروش سکه روشن باشد پاداش خودکار داده نمی‌شود، وگرنه یک سکه دو بار پول می‌شود
                amount = 0 if rates.sell_price else a["coins_awarded"] * rates.auto_reward
                if amount > 0:
                    wallet.add_balance(uid, amount, kind="exam_reward", ref=f"exam:{a['id']}",
                                       note=f"پاداش آزمون «{a['title']}»")
                    wallet_added = amount
            except Exception as e:
                print(f"[exam_center] wallet reward failed: {e!r}")

        # ۳) پیام نتیجه به چت ربات (در ترد جدا تا درخواست API معطل نشود)
        title = html.escape(a["title"] or "آزمون")
        status_line = "⏰ زمان آزمون تمام شد و به‌صورت خودکار ثبت شد.\n\n" if a["status"] == "expired" else ""
        text = (
            f"🧪 <b>کارنامه‌ی آزمون</b>\n«{title}»\n\n{status_line}"
            f"🎯 درصد: <b>{fa(a['score_percent'])}٪</b>\n"
            f"✅ درست: {fa(a['correct_count'])}   ❌ غلط: {fa(a['wrong_count'])}   ⚪️ نزده: {fa(a['blank_count'])}\n"
            f"⏱ زمان: {fmt_duration(a['time_spent_sec'])} از {fmt_duration(a['duration_sec'])}\n"
            f"🪙 سکه‌ی این آزمون: <b>{fa(a['coins_awarded'])}</b>"
        )
        if wallet_added:
            text += f"\n💰 افزوده‌شده به کیف پول: {fa(wallet_added)}"
        if a["is_practice"]:       # تمرین زمان و سکه ندارد
            text = (f"📖 <b>نتیجه‌ی تمرین</b>\n«{title}»\n\n"
                    f"✅ درست: {fa(a['correct_count'])}   ❌ غلط: {fa(a['wrong_count'])}   "
                    f"⚪️ نزده: {fa(a['blank_count'])}")
        elif a["negative_marking"]:
            text += "\n➖ با نمره‌ی منفی"
        if a.get("silent"):        # بازیابی نتیجه‌ی قبلی سایت: پیام دوباره فرستاده نمی‌شود
            return
        label = "📄 مشاهده‌ی کارنامه و پاسخ تشریحی"
        if a.get("result_url"):    # آزمون سایت: کارنامه در خود سایت است
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton(label, url=a["result_url"]))
        else:
            url = webapp_url(a["id"])
            kb = _open_kb(types, label, url) if url else None

        def _send():
            try:
                self.bot.send_message(uid, text, reply_markup=kb)
            except Exception as e:
                print(f"[exam_center] notify failed for {uid}: {e!r}")

        threading.Thread(target=_send, daemon=True).start()


# ---------------------------------------------------------------------
# هندلرها و دکمه‌ی منو
# ---------------------------------------------------------------------
def register_handlers(bot) -> None:
    from telebot import types
    import bot_core

    btn_text = bot_core.MENU_BUTTONS.get("exam_center", EXAM_BTN_FALLBACK)

    def _open(chat_id: int, uid: int) -> None:
        try:
            bot_core.clear_state(uid)
        except Exception:
            pass
        from . import site_access
        if site_access.site_mode():
            site_access.send_link(bot, chat_id, uid, default_access_check)
            return
        url = webapp_url()
        if not url.startswith("https://"):
            bot.send_message(chat_id, "⚠️ آدرس مینی‌اپ هنوز تنظیم نشده (EXAM_WEBAPP_URL).")
            return
        bot.send_message(
            chat_id,
            intro_text(coins=not bot_core.IS_CHILD_BOT),
            parse_mode="HTML",
            reply_markup=_open_kb(types, "🚀 ورود به مرکز آزمون", url))

    @bot.message_handler(commands=["exam"], chat_types=["private"])
    def cmd_exam(message):
        _open(message.chat.id, message.from_user.id)

    @bot.message_handler(func=lambda m: getattr(m, "text", None) == btn_text
                         and getattr(m.chat, "type", "") == "private")
    def btn_exam(message):
        _open(message.chat.id, message.from_user.id)


def setup_menu_button(bot) -> None:
    """دکمه‌ی Menu (کنار فیلد پیام) را به مینی‌اپ وصل می‌کند.
    توجه: initData فقط برای Menu Button / دکمه‌ی اینلاین / لینک مستقیم کامل می‌آید؛
    دکمه‌ی KeyboardButton(web_app=...) در کیبورد معمولی initData ندارد و برای احراز هویت مناسب نیست."""
    from telebot import types
    url = webapp_url()
    if not url.startswith("https://"):
        print("[exam_center] EXAM_WEBAPP_URL تنظیم نیست؛ دکمه‌ی منو ساخته نشد.")
        return
    try:
        bot.set_chat_menu_button(
            menu_button=types.MenuButtonWebApp(text="\u200eمرکز آزمون", web_app=types.WebAppInfo(url=url)))
    except Exception as e:
        print(f"[exam_center] set_chat_menu_button failed: {e!r}")
