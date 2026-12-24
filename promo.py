# -*- coding: utf-8 -*-
"""پیام‌های تبلیغاتیِ هدایت‌شونده: t.me/<bot>?start=p_<بخش> → استارت و باز شدن همان بخش."""
import html
import random
import re

PREFIX = "p_"

# کلید: (برچسب دکمه، دستوری که باز می‌کند، تیتر، معرفی، ویژگی‌ها، متن لینک، فقط ربات مادر)
SECTIONS = {
    "home": ("🌟 کل ربات", None, "ربات مطالعه", "درس خوندن رو منظم و رقابتی کن.",
             ["📝 ثبت گزارش روزانه", "🔥 استریک و آمار", "🏆 رتبه‌بندی"], "ورود به ربات", False),
    "report": ("📝 ثبت گزارش", "report", "امروز چقدر خوندی؟", "همون‌طور که حرف می‌زنی بنویس؛ ربات می‌فهمه و ثبت می‌کنه.",
               ["⏱ ساعت مطالعه", "✍️ تعداد تست و صفحه", "📚 درس‌هایی که خوندی"], "ثبت گزارش امروز", False),
    "leaderboard": ("🏆 رتبه‌بندی", "leaderboard", "رتبه‌ات چنده؟", "خودت رو با بقیه مقایسه کن و بالا برو.",
                    ["🥇 جدول برترین‌ها", "👥 رقابت گروهی و کلی"], "دیدن رتبه‌بندی", False),
    "stats": ("📊 آمار", "stats", "پیشرفتت رو ببین", "همه‌ی تلاش‌هات یک‌جا و مرتب.",
              ["📈 ساعت، تست و صفحه", "🗓 مرور روند مطالعه"], "دیدن آمار من", False),
    "streak": ("🔥 استریک", "streak", "زنجیره رو پاره نکن!", "هر روز بخون و شعله‌ات رو روشن نگه دار.",
               ["🔥 شمارش روزهای پیاپی"], "دیدن استریک من", False),
    "goals": ("🎯 اهداف", "goals", "هدف داری؟", "هدفت رو مشخص کن و قدم‌به‌قدم برس.",
              ["🎯 تعیین و پیگیری هدف مطالعه"], "رفتن به اهداف", False),
    "exam": ("🧪 مرکز آزمون", "exam", "خودت رو محک بزن", "آزمون چهارگزینه‌ای با کارنامه.",
             ["✅ کارنامه", "💡 پاسخ تشریحی"], "شروع آزمون", True),
    "medals": ("🏅 مدال‌ها", "medals", "ویترین افتخاراتت", "تلاشت رو به مدال تبدیل کن.",
               ["🏅 مدال‌های قابل کسب"], "دیدن مدال‌ها", True),
    "wallet": ("👛 کیف پول", "wallet", "کیف پول ربات", "موجودی و تراکنش‌هات همیشه در دسترس.",
               ["💳 شارژ و مدیریت موجودی"], "باز کردن کیف پول", True),
    "mybot": ("🤖 ساخت ربات", "mybot", "ربات خودت رو داشته باش", "بدون کدنویسی، ربات اختصاصی بساز.",
              ["⚙️ راه‌اندازی از داخل تلگرام"], "ساخت ربات من", True),
    # تبلیغ هر ربات فروشی (کلید = bot_ + شناسه‌ی محصول در bot_factory.PRODUCTS)
    "bot_study": ("📚 فروش: ربات مطالعه", None, "گروه درسی‌ت رو حرفه‌ای کن",
                  "ربات مطالعه و رتبه‌بندی اختصاصی، با اسم و توکن خودت.",
                  ["📝 ثبت گزارش مطالعه", "🏆 رتبه‌بندی و استریک", 
                   "👥 گروه‌های مطالعاتی", "🛠 پنل کامل مدیریت"], "ربات مطالعه می‌خوام", True),
    "bot_shop": ("🛍 فروش: ربات فروشگاهی", None, "فروشگاهت رو بیار توی تلگرام",
                 "ربات فروشگاهی + مینی‌اپ، مستقل و مال خودت.",
                 ["🗂 دسته‌بندی و تنوع محصول", "🛒 سبد خرید در چت و مینی‌اپ", "🎁 کد تخفیف",
                  "💳 ثبت سفارش و کارت‌به‌کارت", "📦 پیگیری سفارش", "📊 خروجی اکسل و بک‌آپ"],
                 "فروشگاه خودم رو می‌سازم", True),
    "bot_uploader": ("🗄 فروش: کتابخانه آپلود", None, "فایل‌هات رو مرتب و امن پخش کن",
                     "کتابخانه‌ی آپلودی هوشمند، همه‌چیز قابل تنظیم از داخل خود ربات.",
                     ["📁 پوشه‌های تو‌در‌تو و جستجو", "🔒 محافظت از فایل (ضد فوروارد)", "⏱ حذف خودکار",
                      "📢 عضویت اجباری و پیام همگانی", "👮 ادمین با دسترسی محدود", "📊 آمار و بکاپ"],
                     "کتابخانه‌ی خودم رو می‌سازم", True),
}
# یک پیام برای هر قابلیتِ دیگر (command=None → از دکمه‌ی منو در BUTTONS باز می‌شود)
SECTIONS.update({
    "smart": ("🧠 ثبت محاوره‌ای", "report", "بنویس، ربات می‌فهمه", "گزارشت رو همون‌طور که حرف می‌زنی بنویس.",
              ["💬 «۴ ساعت و ۵۰ تا تست»", "🔤 عدد حروفی هم قبوله", "✅ قبل از ثبت تأیید می‌کنی"], "امتحان ثبت محاوره‌ای", False),
    "add_test": ("🧾 رکورد تست", None, "تست هر درس، جدا", "تعداد تست هر درس رو جداگانه ثبت کن.",
                 ["📚 انتخاب درس", "✍️ فقط عدد رو بفرست"], "ثبت رکورد تست", False),
    "reports": ("🗂 گزارش‌های قبلی", "reports", "این چند وقت چی خوندی؟", "گزارش‌های آخرت یک‌جا جلوی چشمته.",
                ["🗂 ۱۰ گزارش آخر"], "دیدن گزارش‌های من", False),
    "pdf": ("📄 گزارش PDF", "stats", "کارنامه‌ی مطالعه‌ات، PDF", "پیشرفتت رو با نمودار در یک فایل بگیر.",
            ["📈 نمودار پیشرفت", "📥 فایل قابل ذخیره"], "گرفتن گزارش PDF", False),
    "reminder": ("⏰ یادآوری", None, "یادت نره گزارش بدی", "هر ساعتی که خودت بگی، ربات یادت میندازه.",
                 ["⏰ ساعت دلخواه", "🔔 هر وقت خواستی خاموشش کن"], "تنظیم یادآوری", False),
    "homework": ("📝 یادآور تکلیف", None, "تکلیفت یادت نمیره", "تکلیف رو با تاریخ و ساعت ثبت کن.",
                 ["🗓 تاریخ و ساعت دلخواه", "🔔 یادآوری سر وقت"], "ثبت یادآور تکلیف", False),
    "nickname": ("🎭 اسم مستعار", None, "با اسم دلخواهت رقابت کن", "در رتبه‌بندی با اسم مستعار دیده شو.",
                 ["🎭 اسم دلخواه", "↩️ قابل حذف در هر زمان"], "انتخاب اسم مستعار", False),
    "group": ("👥 گروه من", None, "با هم‌گروهی‌هات بخون", "گروه مطالعاتی خودت رو ببین و انتخاب کن.",
              ["👥 رتبه‌بندی گروهی", "⭐ انتخاب گروه اصلی"], "دیدن گروه من", False),
    "profile": ("👤 پروفایل", None, "پروفایل مطالعه‌ی تو", "اطلاعات و خلاصه‌ی حسابت در یک صفحه.",
                ["✏️ قابل ویرایش"], "دیدن پروفایل من", False),
    "gifts": ("🎁 هدیه‌ها", None, "متن جادویی رو بلدی؟", "وقتی کمپین هدیه فعاله، با نوشتن متن اعلام‌شده جایزه بگیر.",
              ["💰 اعتبار، روز رایگان، مدال یا ربات", "⏳ ظرفیت محدود به تعداد کمپین"], "رفتن به ربات", True),
})

# قابلیت‌هایی که با متن دکمه‌ی منو باز می‌شوند: (نام دیکشنری در bot_core، کلید)
BUTTONS = {
    "add_test": ("MENU_BUTTONS", "add_test"), "reminder": ("SETTINGS_BUTTONS", "set_reminder"),
    "homework": ("SETTINGS_BUTTONS", "homework"), "nickname": ("SETTINGS_BUTTONS", "nickname"),
    "group": ("SETTINGS_BUTTONS", "set_group"), "profile": ("SETTINGS_BUTTONS", "profile"),
}

TRY = {
    "report": "لینک رو بزن، تاریخ رو انتخاب کن و امروزت رو ثبت کن.",
    "smart": "تاریخ رو انتخاب کن و بنویس: «۳ ساعت فیزیو و ۴۰ تا تست».",
    "add_test": "درس رو انتخاب کن و تعداد تست رو بفرست.",
    "leaderboard": "حوزه رو انتخاب کن و معیار (ساعت، تست…) رو بزن.",
    "stats": "لینک رو بزن؛ خلاصه‌ی امروز، هفته و ماهت میاد.",
    "pdf": "در صفحه‌ی آمار، «دریافت گزارش کامل (PDF)» رو بزن.",
    "reports": "لینک رو بزن تا فهرست گزارش‌ها باز بشه.",
    "streak": "استریک و بهترین رکوردت رو همون‌جا ببین.",
    "goals": "پیشرفت هدفت رو ببین؛ تنظیم هدف از ⚙️ تنظیمات.",
    "reminder": "ساعت رو بفرست، مثلاً 21:30.",
    "homework": "لینک رو بزن و اولین تکلیفت رو اضافه کن.",
    "nickname": "اسم دلخواهت رو بفرست.",
    "group": "گروه‌هات رو ببین و اصلی رو انتخاب کن.",
    "profile": "پروفایلت رو باز کن و کاملش کن.",
    "exam": "آزمون رو باز کن و اولین سؤال رو جواب بده.",
    "medals": "مدال‌ها و شرط هرکدوم رو ببین.",
    "wallet": "موجودی و تراکنش‌هات رو باز کن.",
    "mybot": "نوع ربات رو انتخاب کن و مرحله‌ها رو ببین.",
    "gifts": "متن اعلام‌شده رو دقیق، در چت خصوصی ربات بنویس.",
}

# جمله‌ی اولِ هر تبلیغ؛ چیزی که انگشت را از اسکرول نگه می‌دارد. اگر بخشی قلاب نداشت، تیتر به‌جایش می‌آید.
HOOKS = {
    "home": "گفتی «از شنبه»… چند تا شنبه گذشته؟",
    "report": "امشب اگه بپرسن امروز چقدر خوندی، عددش رو داری؟",
    "smart": "فرم پر کردن نداره. فقط بگو چی خوندی.",
    "add_test": "فکر می‌کنی کدوم درس رو کمتر تست زدی؟",
    "leaderboard": "وقتی تو استراحت می‌کنی، بقیه چقدر خوندن؟",
    "stats": "حس می‌کنی زیاد خوندی. عددها چی میگن؟",
    "pdf": "کل زحمتت، توی یک فایل که میشه نشونش داد.",
    "reports": "سه‌شنبه‌ی پیش چی خوندی؟ یادته؟",
    "streak": "چند روز پشت‌سرهم دووم میاری؟",
    "goals": "هدفی که عدد نداره، فقط آرزوئه.",
    "reminder": "خوندی ولی ثبتش یادت رفت؟",
    "homework": "«وای! تحویلش امروز بود؟» دیگه بسه.",
    "nickname": "رقابت کن، بدون اینکه کسی بفهمه تویی.",
    "group": "تنها خوندن سخته. با گروهت بخون.",
    "profile": "کارنامه‌ی تلاشت، یه‌جا.",
    "exam": "فکر می‌کنی بلدی؟ ثابتش کن.",
    "medals": "کدوم مدال هنوز مال تو نیست؟",
    "wallet": "موجودیت چقدره؟ با یه لمس ببین.",
    "mybot": "یه ربات به اسم خودت، بدون یک خط کد.",
    "gifts": "یه متن درست، شاید یه جایزه.",
    "bot_study": "هنوز ساعت مطالعه‌ی بچه‌ها رو دستی جمع می‌زنی؟",
    "bot_shop": "هنوز سفارش‌ها رو لابه‌لای پیام‌ها گم می‌کنی؟",
    "bot_uploader": "«اون جزوه رو دوباره می‌فرستی؟» برای آخرین بار.",
}

# قالب پیش‌فرض هر بخش (شماره در STYLES)
DEFAULT_STYLE = {
    "home": 0, "report": 0, "smart": 2, "add_test": 6, "leaderboard": 5, "stats": 6, "pdf": 1, "reports": 2,
    "streak": 5, "goals": 8, "reminder": 4, "homework": 4, "nickname": 3, "group": 7, "profile": 1,
    "exam": 8, "medals": 5, "wallet": 9, "mybot": 3, "gifts": 3, "bot_study": 6, "bot_shop": 6, "bot_uploader": 2,
}

NO_ACCESS_NEEDED = {"wallet", "mybot", "bot_study", "bot_shop", "bot_uploader"}


def available(child: bool) -> dict:
    return {k: v for k, v in SECTIONS.items() if not (child and v[6])}


def parse_payload(text: str, child: bool):
    """«/start p_exam» → "exam"؛ وگرنه None."""
    parts = (text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].startswith(PREFIX):
        return None
    key = parts[1][len(PREFIX):].strip()
    return key if key in available(child) else None


def build(key: str, bot_username: str, price: str = "", style: int = None):
    """(متن HTML، لینک، متن دکمه)"""
    _, _, title, intro, features, cta, _ = SECTIONS[key]
    link = f"https://t.me/{bot_username}?start={PREFIX}{key}"
    if key in TRY:
        intro += f"\n\n🧪 امتحانش کن: {TRY[key]}"
    if style is None:
        style = DEFAULT_STYLE.get(key, 0)
    return card(title, intro, features, link, cta, price, style, HOOKS.get(key, "")), link, f"🚀 {cta}"


# ---------------------------------------------------------------- قالب‌ها
# هر قالب ساختار و لحن خودش را دارد، نه فقط ایموجیِ متفاوت.
# h=قلاب، t=تیتر، i=معرفی (ممکن است خالی)، f=ویژگی‌ها، a=لینک آماده، p=قیمت (ممکن است خالی)
# همه‌ی ورودی‌ها از قبل escape شده‌اند.

def _plain(features):
    """ویژگی‌ها بدون ایموجیِ ابتدای خط (برای قالب‌هایی که نشانه‌ی خودشان را دارند)."""
    return [re.sub(r"^[^\w«(]+", "", x) or x for x in features]


def _join(*blocks):
    return "\n\n".join(b for b in blocks if b)


def _rows(items, mark=""):
    return "\n".join(f"{mark}{x}" for x in items)


def _quote(body, expandable=False):
    attr = " expandable" if expandable else ""
    return f"<blockquote{attr}>{body}</blockquote>" if body else ""


def _price(p):
    return f"💳 <b>{p} تومان</b> · اشتراک یک‌ساله" if p else ""


def _punch(h, t, i, f, a, p):
    return _join(f"<b>{h}</b>", i, _quote(f"<b>{t}</b>" + ("\n" + _rows(f) if f else "")),
                 _price(p), f"👈 {a}")


def _magazine(h, t, i, f, a, p):
    return _join(f"▍<b>{t}</b>\n▍<i>{h}</i>" if h != t else f"▍<b>{t}</b>", i,
                 _rows(_plain(f), "◆ "), _price(p), f"━━━━━━━━\n{a}  ←")


def _chat(h, t, i, f, a, p):
    return _join(f"👤 <b>دوستت:</b>\n{_quote(h)}", f"🙋 <b>تو:</b>\n{_quote('یه چیزی پیدا کردم: <b>' + t + '</b>')}",
                 i, _rows(f), _price(p), f"👤 لینکش؟\n🙋 بفرما: {a}")


def _secret(h, t, i, f, a, p):
    hidden = _rows(f)
    return _join(f"🤫 <b>این رو دیدی؟</b>\n{h}", hidden and f"روی کادرِ مات بزن 👇\n<tg-spoiler>{hidden}</tg-spoiler>",
                 f"<b>{t}</b>" + (f"\n{i}" if i else ""), _price(p), f"🔓 {a}")


def _notify(h, t, i, f, a, p):
    return _join(f"🔔 <b>۱ پیام خوانده‌نشده</b>", _quote(f"<b>{t}</b>\n{h}" if h != t else f"<b>{t}</b>"),
                 i, _rows(f), _price(p), f"📲 بازش کن: {a}")


def _challenge(h, t, i, f, a, p):
    return _join(f"🔥 <b>چالش امروز</b>\n<u>{h}</u>", i,
                 f"🎯 <b>{t}</b>" + ("\n" + _rows(_plain(f), "▸ ") if f else ""),
                 _price(p), f"جرئتش رو داری؟ 👇\n⚔️ {a}")


def _solution(h, t, i, f, a, p):
    return _join(f"😩 <b>{h}</b>", "⬇️", f"💡 <b>راه‌حل: {t}</b>" + (f"\n{i}" if i else ""),
                 _quote(_rows(_plain(f), "✔️ ")), _price(p), f"😌 {a}")


def _vip(h, t, i, f, a, p):
    return _join("┏━━━ 🎟 <b>دعوت ویژه</b> ━━━┓", f"<b>{t}</b>\n<i>{h}</i>" if h != t else f"<b>{t}</b>",
                 i, _rows(_plain(f), "✦ "), _price(p), f"┗━━ {a} ━━┛")


def _quiz(h, t, i, f, a, p):
    return _join(f"🤔 <b>{h}</b>", "الف) بعداً بهش فکر می‌کنم 😴\nب) همین الان امتحانش می‌کنم 😎",
                 f"اگه «ب» رو انتخاب کردی:\n<b>{t}</b>" + (f"\n{i}" if i else ""),
                 _quote(_rows(f), expandable=True), _price(p), f"✅ {a}")


def _short(h, t, i, f, a, p):
    return _join(f"⚡️ <b>{h}</b>", t if h != t else " | ".join(_plain(f)[:3]), _price(p), f"👈 {a}")


STYLES = [
    ("ضربه‌ای", _punch), ("مجله‌ای", _magazine), ("گفت‌وگو", _chat), ("رازآلود", _secret),
    ("اعلان", _notify), ("چالش", _challenge), ("مشکل و راه‌حل", _solution), ("دعوت ویژه", _vip),
    ("دوگزینه‌ای", _quiz), ("خیلی کوتاه", _short),
]


def card(title: str, intro: str, features: list, link: str, cta: str, price: str = "", style: int = 0,
         hook: str = "") -> str:
    """پیام تبلیغاتی (HTML تلگرام) با قالب شماره‌ی style."""
    e = html.escape
    anchor = f'<a href="{link}"><b>{e(cta)}</b></a>'
    render = STYLES[style % len(STYLES)][1]
    return render(e(hook or title), e(title), e(intro or ""), [e(f) for f in features], anchor, e(price))


def split_style(data: str):
    """«p_3:5» → ("p_3", 5)؛ بدون شماره → (data, None)."""
    key, sep, num = data.rpartition(":")
    if sep and num.isdigit():
        return key, int(num) % len(STYLES)
    return data, None


def send_style_picker(bot, chat_id: int, base: str, current: int, old_message_id=None):
    """منوی قالب‌ها در پیامی جدا، تا دکمه‌هایش همراه تبلیغ فوروارد نشود."""
    from telebot import types

    if old_message_id:                 # منوی قبلی پاک شود که چت شلوغ نشود
        try:
            bot.delete_message(chat_id, old_message_id)
        except Exception:
            pass
    kb = types.InlineKeyboardMarkup(row_width=3)
    kb.add(*[types.InlineKeyboardButton(("✅ " if n == current else "") + name, callback_data=f"{base}:{n}")
             for n, (name, _) in enumerate(STYLES)])
    other = random.choice([n for n in range(len(STYLES)) if n != current])
    kb.row(types.InlineKeyboardButton("🎲 قالب تصادفی", callback_data=f"{base}:{other}"))
    bot.send_message(chat_id, f"🎨 قالب {current + 1} از {len(STYLES)}: {STYLES[current][0]}\n"
                              "پیام بالا را فوروارد کن، یا قالب دیگری انتخاب کن 👇", reply_markup=kb)
