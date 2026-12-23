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
                  ["📝 ثبت گزارش مطالعه", "🏆 رتبه‌بندی و استریک", "🧠 کوییز گروهی",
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
    "quiz": ("❓ کوییز گروهی", None, "گروهتون رو به چالش بکش", "کوییز چندنفره، داخل گروه خودتون.",
             ["🎲 انتخاب درس و تعداد سؤال", "🏁 اعلام نتیجه در پایان"], "افزودن ربات به گروه", False),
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
    "quiz": "ربات رو به گروه اضافه کن؛ ادمین ربات یا دستیار کوییز /quiz رو بزنه.",
    "exam": "آزمون رو باز کن و اولین سؤال رو جواب بده.",
    "medals": "مدال‌ها و شرط هرکدوم رو ببین.",
    "wallet": "موجودی و تراکنش‌هات رو باز کن.",
    "mybot": "نوع ربات رو انتخاب کن و مرحله‌ها رو ببین.",
    "gifts": "متن اعلام‌شده رو دقیق، در چت خصوصی ربات بنویس.",
}

# قالب پیش‌فرض هر بخش (شماره در STYLES)
DEFAULT_STYLE = {
    "report": 3, "smart": 13, "add_test": 17, "leaderboard": 11, "stats": 6, "pdf": 2, "reports": 7,
    "streak": 24, "goals": 9, "reminder": 20, "homework": 18, "nickname": 23, "group": 5, "profile": 1,
    "quiz": 14, "exam": 15, "medals": 16, "wallet": 8, "mybot": 4, "gifts": 22,
}

NO_ACCESS_NEEDED = {"wallet", "mybot", "quiz", "bot_study", "bot_shop", "bot_uploader"}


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
    if key == "quiz":                  # کوییز فقط در گروه است
        link = f"https://t.me/{bot_username}?startgroup=quiz"
    if key in TRY:
        intro += f"\n\n🧪 امتحانش کن: {TRY[key]}"
    if style is None:
        style = DEFAULT_STYLE.get(key, 0)
    return card(title, intro, features, link, cta, price, style), link, f"🚀 {cta}"


# ---------------------------------------------------------------- قالب‌ها
# هر قالب: t=تیتر، i=معرفی (ممکن است خالی)، f=ویژگی‌ها، a=لینک آماده، p=قیمت (ممکن است خالی)
# همه‌ی ورودی‌ها از قبل escape شده‌اند.

def _plain(features):
    """ویژگی‌ها بدون ایموجیِ ابتدای خط (برای قالب‌هایی که نشانه‌ی خودشان را دارند)."""
    return [re.sub(r"^[^\w«(]+", "", x) or x for x in features]


def _join(*blocks):
    return "\n\n".join(b for b in blocks if b)


def _price(p, label="💰"):
    return f"{label} <b>{p}</b> تومان — اشتراک یک‌ساله" if p else ""


def _classic(t, i, f, a, p):
    return _join(f"✨ <b>{t}</b> ✨", i and f"<blockquote>{i}</blockquote>", "\n".join(f),
                 _price(p, "💰 فقط"), f"👇 همین حالا امتحان کن\n🚀 {a}")


def _minimal(t, i, f, a, p):
    return _join(f"<b>{t}</b>", i, " • ".join(_plain(f)), _price(p, "قیمت:"), f"← {a}")


def _framed(t, i, f, a, p):
    line = "━━━━━━━━━━━━"
    return _join(f"{line}\n💎 <b>{t}</b>\n{line}", i, "\n".join(f"▫️ {x}" for x in _plain(f)),
                 _price(p), f"{line}\n🔗 {a}")


def _curious(t, i, f, a, p):
    return _join("👀 <b>این رو دیدی؟</b>", f"🔹 <b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f), _price(p), f"خودت ببین 👈 {a}")


def _news(t, i, f, a, p):
    return _join(f"📣 <b>معرفی | {t}</b>", i, "🔸 <b>امکانات:</b>\n" + "\n".join(f),
                 _price(p, "🏷 قیمت:"), f"📲 {a}")


def _friendly(t, i, f, a, p):
    return _join("سلام رفیق 👋\nیه چیز به‌دردبخور برات فرستادم:", f"🌱 <b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f), _price(p), f"یه سر بزن 😉\n👉 {a}")


def _checklist(t, i, f, a, p):
    return _join(f"📋 <b>{t}</b>", i, "<b>چی داره؟</b>\n" + "\n".join(f"✅ {x}" for x in _plain(f)),
                 _price(p), f"☑️ {a}")


def _folded(t, i, f, a, p):
    rows = "\n".join(f)
    return _join(f"🗂 <b>{t}</b>", i, f"<blockquote expandable>{rows}</blockquote>", _price(p), f"▶️ {a}")


def _tree(t, i, f, a, p):
    items = _plain(f)
    rows = [f"├ {x}" for x in items[:-1]] + [f"└ {x}" for x in items[-1:]]
    return _join(f"🌳 <b>{t}</b>" + ("\n" + "\n".join(rows) if rows else ""), i and f"<i>{i}</i>",
                 _price(p), f"🌿 {a}")


def _steps(t, i, f, a, p):
    return _join(f"🧭 <b>{t}</b>", i, "\n".join(f),
                 f"<b>شروع در سه قدم:</b>\n۱) بزن روی {a}\n۲) دکمه‌ی Start\n۳) تمام! 🎉", _price(p))


def _short(t, i, f, a, p):
    return _join(f"⚡️ <b>{t}</b>\n{i or ' | '.join(_plain(f)[:3])}", _price(p), f"👈 {a}")


def _energetic(t, i, f, a, p):
    return _join("🔥 <b>وقتشه شروع کنی!</b>", f"🎯 <b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f"💪 {x}" for x in _plain(f)), _price(p), f"🚀 {a} 🚀")


def _invite(t, i, f, a, p):
    return _join("💌 <b>دعوت‌نامه</b>", f"تو هم دعوتی به <b>«{t}»</b>", i and f"<i>{i}</i>",
                 "\n".join(f"🔸 {x}" for x in _plain(f)), _price(p), f"🎟 ورود از اینجا: {a}")


def _dialog(t, i, f, a, p):
    return _join("🗣 — یه چیز خوب سراغ داری؟\n💬 — آره، اینو ببین:", f"<b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f), "🗣 — از کجا برم؟\n" + f"💬 — از اینجا: {a}", _price(p))


def _faq(t, i, f, a, p):
    rows = "\n".join(f)
    return _join(f"❓ <b>{t}</b>", i and f"<b>قضیه چیه؟</b>\n{i}", rows and f"<b>چی داره؟</b>\n{rows}",
                 _price(p, "<b>قیمتش؟</b>"), f"<b>چطور شروع کنم؟</b>\n{a}")


def _ticket(t, i, f, a, p):
    cut = "✂️ - - - - - - - - - -"
    return _join(f"🎫 <b>بلیت ورود</b>\n{cut}", f"<b>{t}</b>" + (f"\n{i}" if i else ""), "\n".join(f),
                 _price(p), f"{cut}\n🚪 {a}")


def _poster(t, i, f, a, p):
    return _join(f"🟦🟦🟦🟦🟦\n<b>{t}</b>\n🟦🟦🟦🟦🟦", i, "\n".join(f), _price(p), f"⬇️⬇️⬇️\n{a}")


def _numbered(t, i, f, a, p):
    keys = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    return _join(f"🔢 <b>{t}</b>", i, "\n".join(f"{keys[n % 10]} {x}" for n, x in enumerate(_plain(f))),
                 _price(p), f"👆 {a}")


def _letter(t, i, f, a, p):
    return _join("✉️ <b>سلام!</b>", f"خواستم <b>«{t}»</b> رو بهت معرفی کنم.", i, "\n".join(f),
                 _price(p), f"اگر به کارت اومد: {a}\nموفق باشی 🌷")


def _quote(t, i, f, a, p):
    head = f"<blockquote><b>{t}</b>" + (f"\n{i}" if i else "") + "</blockquote>"
    return _join(head, "\n".join(f"◂ {x}" for x in _plain(f)), _price(p), f"📎 {a}")


def _night(t, i, f, a, p):
    return _join(f"🌙 <b>قبل از خواب یه نگاه بنداز</b>", f"⭐️ <b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f), _price(p), f"🌠 {a}")


def _morning(t, i, f, a, p):
    return _join("☀️ <b>صبح یا شب، هر وقت دیدی:</b>", f"🌼 <b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f), _price(p), f"🌻 {a}")


def _gift_box(t, i, f, a, p):
    return _join(f"🎁 <b>بازش کن ببین چی داره!</b>\n<b>{t}</b>", i,
                 "\n".join(f"🎀 {x}" for x in _plain(f)), _price(p), f"📦 {a}")


def _secret(t, i, f, a, p):
    hidden = "\n".join(f)
    return _join(f"🤫 <b>{t}</b>", i, hidden and f"برای دیدن امکانات بزن روی کادر:\n<tg-spoiler>{hidden}</tg-spoiler>",
                 _price(p), f"🔓 {a}")


def _rocket(t, i, f, a, p):
    return _join("3️⃣… 2️⃣… 1️⃣… 🚀", f"<b>{t}</b>" + (f"\n{i}" if i else ""),
                 "\n".join(f"🛰 {x}" for x in _plain(f)), _price(p), f"🪐 {a}")


STYLES = [
    ("کلاسیک", _classic), ("مینیمال", _minimal), ("قاب‌دار", _framed), ("کنجکاوی", _curious),
    ("خبری", _news), ("دوستانه", _friendly), ("چک‌لیست", _checklist), ("جمع‌شونده", _folded),
    ("درختی", _tree), ("سه قدم", _steps), ("خیلی کوتاه", _short), ("پرانرژی", _energetic),
    ("دعوت‌نامه", _invite),
    ("گفت‌وگو", _dialog), ("پرسش و پاسخ", _faq), ("بلیت", _ticket), ("پوستر", _poster),
    ("شماره‌دار", _numbered), ("نامه", _letter), ("نقل‌قول", _quote), ("شبانه", _night),
    ("روزانه", _morning), ("هدیه", _gift_box), ("رازآلود", _secret), ("موشکی", _rocket),
]


def card(title: str, intro: str, features: list, link: str, cta: str, price: str = "", style: int = 0) -> str:
    """پیام تبلیغاتی (HTML تلگرام) با قالب شماره‌ی style."""
    e = html.escape
    anchor = f'<a href="{link}"><b>{e(cta)}</b></a>'
    render = STYLES[style % len(STYLES)][1]
    return render(e(title), e(intro or ""), [e(f) for f in features], anchor, e(price))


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
