# -*- coding: utf-8 -*-
"""راهنمای HTML معرفی هر ربات، برای دیدن «قبل از خرید».
قیمت موقع ساخت فایل از تنظیمات فروش گذاشته می‌شود تا هیچ‌وقت قدیمی نباشد."""
import html

# هر محصول: شعار، دکمه‌های نمونه، بخش کاربر، بخش مدیر، سناریوی شروع، مناسب چه کسی
GUIDES = {
    "study": dict(
        tagline="گزارش مطالعه، رقابت و کوییز برای گروه درسی خودت",
        fit="مشاور تحصیلی، نماینده‌ی کلاس، مدیر گروه مطالعه و آموزشگاه.",
        keys=["📚 ثبت/ویرایش گزارش", "📊 آمار من", "🏆 رتبه‌بندی", "🔥 استریک", "🎯 اهداف ماهانه", "⚙️ تنظیمات"],
        user=[
            ("📚 گزارش روزانه", "ساعت مطالعه، تعداد تست و صفحه و نام درس‌ها در چند پیام کوتاه ثبت می‌شود."),
            ("📊 آمار من", "خلاصه‌ی امروز، هفته و ماه، به‌همراه گزارش PDF نموداردار."),
            ("🏆 رتبه‌بندی", "جدول گروه یا کل ربات بر اساس ساعت، تست، صفحه یا استریک."),
            ("🔥 استریک و 🎯 هدف", "روزهای پیاپی گزارش و پیشرفت هدف ماهانه."),
            ("⏰ یادآوری", "هر کاربر ساعت یادآوری خودش را تنظیم می‌کند."),
            ("🧠 کوییز گروهی", "مسابقه‌ی سؤال‌وجواب داخل گروه با اعلام نتیجه."),
        ],
        admin=[
            ("👥 کاربران و عضویت", "لیست کاربران، مدت رایگان، VIP و محرومیت خودکار."),
            ("📢 کانال اجباری و پیام همگانی", "عضویت در کانالت را الزامی کن و به همه پیام بده."),
            ("📤 بانک سؤال", "سؤال‌های کوییز خودت را با فایل JSON اضافه کن."),
            ("💾 خروجی و بک‌آپ", "خروجی اکسل و بک‌آپ خودکار در گروه خودت."),
        ],
        start=["ربات را به گروه مطالعه اضافه و ادمینش کن.", "در گروه بنویس /addgroup", "لینک ربات را برای بچه‌ها بفرست."],
    ),
    "shop": dict(
        tagline="فروشگاه خودت داخل تلگرام، با مینی‌اپ و سبد خرید",
        fit="فروشنده‌های تلگرام و اینستاگرام که می‌خواهند سفارش‌ها مرتب ثبت شود.",
        keys=["🛍 ورود به فروشگاه", "🛒 سبد خرید", "🎁 کد تخفیف", "📦 پیگیری سفارش"],
        user=[
            ("🛍 ویترین", "محصولات دسته‌بندی‌شده با چند تصویر و تنوع رنگ و سایز."),
            ("🛒 سبد مشترک", "سبد خرید در چت و مینی‌اپ یکی است."),
            ("💳 ثبت سفارش", "پرداخت کارت‌به‌کارت به کارت خودت و ارسال فیش."),
            ("📦 پیگیری", "وضعیت سفارش و دکمه‌ی پیگیری مرسوله در سایت پست ایران."),
        ],
        admin=[
            ("🎨 ظاهر فروشگاه", "نام، متن خوش‌آمد، شماره کارت و نام صاحب کارت."),
            ("🗂 محصول و موجودی", "دسته، محصول، تنوع و موجودی؛ کاهش موجودی خودکار است."),
            ("🎁 تخفیف و ارسال", "کد تخفیف درصدی یا مبلغی و روش‌های ارسال."),
            ("📈 گزارش و جستجو", "فروش امروز، هفته و ماه و پیدا کردن سفارش با شماره، موبایل یا نام."),
            ("💲 ابزار سریع", "تغییر گروهی قیمت و موجودی، کپی محصول، یادآوری پرداخت، پیام به مشتری و گزارش شبانه."),
            ("👥 ادمین کمکی و امنیت", "همکار فقط فیش و سفارش را می‌بیند؛ مشتری مزاحم مسدود می‌شود."),
            ("💾 خروجی و بک‌آپ", "خروجی اکسل و بک‌آپ کامل و خودکار."),
        ],
        start=["در ربات /panel را بزن.", "نام فروشگاه و شماره کارتت را وارد کن.", "اولین محصول را اضافه کن و لینک ربات را پخش کن."],
    ),
    "uploader": dict(
        tagline="فایل‌هایت را پوشه‌بندی کن و امن به دست مخاطب برسان",
        fit="مدرس‌ها، کانال‌های جزوه و فیلم، و هر کسی که فایل زیاد پخش می‌کند.",
        keys=["📚 کتابخانه", "🔍 جستجو", "ℹ️ درباره", "💬 پشتیبانی"],
        user=[
            ("📁 پوشه‌های تو‌در‌تو", "تا ۸ سطح، مثل دانشگاه ← ترم ← درس ← جزوه‌ها."),
            ("🔍 جستجو", "کاربر فایل را با جستجو پیدا می‌کند."),
            ("📥 دریافت یک‌جا", "همه‌ی فایل‌های یک پوشه با یک کلیک."),
        ],
        admin=[
            ("📤 آپلود آسان", "سند، ویدیو، صدا و عکس؛ هر فایل تا ۲ گیگابایت طبق محدودیت تلگرام."),
            ("🔐 محافظت", "عضویت اجباری، ضد فوروارد و حذف خودکار."),
            ("🎨 شخصی‌سازی", "متن‌ها، دکمه‌ها و کپشن فایل‌ها را از داخل ربات عوض کن."),
            ("📊 مدیریت", "آمار، پیام همگانی، ادمین با دسترسی محدود و بک‌آپ."),
        ],
        start=["در ربات /panel را بزن.", "یک پوشه بساز و فایل‌ها را بفرست.", "لینک ربات را برای مخاطبانت بفرست."],
    ),
}

_CSS = """
:root{color-scheme:light dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.9 Vazirmatn,Tahoma,sans-serif}
main{max-width:640px;margin:auto;padding:16px}
header{padding:12px 0 4px}
h1{margin:0;font-size:30px;line-height:1.5;font-weight:800}
header p{margin:4px 0 18px;color:var(--mute)}
h2{display:flex;align-items:center;gap:10px;font-size:20px;line-height:1.6;margin:36px 0 12px}
h2:before{content:"";flex:none;width:6px;height:24px;border-radius:6px;background:var(--c)}
dl{margin:0;display:grid;gap:10px}
dl div{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 16px}
dt{font-weight:800}dd{margin:0;color:var(--mute)}
ol{list-style:none;margin:0;padding:0;counter-reset:s}
ol li{counter-increment:s;display:flex;gap:12px;margin-bottom:10px;align-items:center}
ol li:before{content:counter(s,persian);background:var(--c);color:var(--on);border-radius:50%;min-width:32px;height:32px;display:grid;place-items:center;font-weight:800}
details{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 16px;margin-bottom:8px}
summary{cursor:pointer;font-weight:700}
.end{margin-top:36px;text-align:center;background:var(--card);border:2px solid var(--c);border-radius:16px;padding:22px}
.end b{font-size:26px;display:block;color:var(--c)}
a.btn{display:inline-block;margin-top:12px;background:var(--c);color:var(--on);text-decoration:none;border-radius:10px;padding:10px 24px;font-weight:700}
.mock{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:14px;margin-bottom:12px}
.mock small{display:block;text-align:center;color:var(--mute);margin-top:8px}
.keys{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.keys span{border:1px solid var(--line);background:var(--card);border-radius:10px;padding:8px;text-align:center;font-size:14px}
"""

# تم هر ربات: (رنگ‌ها، استایل اختصاصی، نمای نمونه)
_THEMES = {
    # دفتر درسی: نشانگر زرد و جدول رتبه‌بندی
    "study": (
        ":root{--c:#2f49c9;--on:#fff;--bg:#f7f8fc;--card:#fff;--ink:#14204a;--mute:#56608a;--line:#d9def2;--hl:#f2b705}"
        "@media(prefers-color-scheme:dark){:root{--c:#8c9dff;--on:#0d1230;--bg:#0d1230;--card:#171e45;--ink:#eef0ff;--mute:#aab2dc;--line:#2c356b;--hl:#ffd34d}}",
        "h1{color:var(--c)}h2:before{background:var(--hl)}"
        ".row{display:grid;grid-template-columns:28px 52px 1fr 68px;gap:8px;align-items:center;padding:7px 0}"
        ".row b{white-space:nowrap;text-align:end}.bar{height:10px;border-radius:9px;background:var(--c);width:var(--w)}",
        "<div class='row'><span>🥇</span><span>سارا</span><i class='bar' style='--w:100%'></i><b>۹ ساعت</b></div>"
        "<div class='row'><span>🥈</span><span>علی</span><i class='bar' style='--w:78%'></i><b>۷ ساعت</b></div>"
        "<div class='row'><span>🥉</span><span>مینا</span><i class='bar' style='--w:61%'></i><b>۵٫۵</b></div>"
        "<small>نمونه‌ی جدول رتبه‌بندی روزانه</small>",
    ),
    # مغازه: سایبان راه‌راه، قفسه‌ی محصول و برچسب قیمت
    "shop": (
        ":root{--c:#0b7a56;--on:#fff;--bg:#fbf8f2;--card:#fff;--ink:#1d2b25;--mute:#5d6d65;--line:#e5dfd2;--sun:#ffb238}"
        "@media(prefers-color-scheme:dark){:root{--c:#4fd6a1;--on:#08251a;--bg:#0f1a16;--card:#18261f;--ink:#eaf5ef;--mute:#a3b8ad;--line:#2b3f35}}",
        "body:before{content:'';display:block;height:46px;background:radial-gradient(circle at 24px 22px,var(--c) 23px,transparent 24px) 0 0/96px 46px,"
        "radial-gradient(circle at 24px 22px,var(--sun) 23px,transparent 24px) 48px 0/96px 46px,"
        "linear-gradient(90deg,var(--c) 50%,var(--sun) 50%) 0 0/96px 23px repeat-x;background-repeat:repeat-x}"
        "header{text-align:center}"
        ".shelf{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;text-align:center;margin-bottom:10px}"
        ".shelf div{border:1px solid var(--line);border-radius:14px;padding:12px 4px;font-size:36px}"
        ".shelf b{display:block;font-size:13px;background:var(--sun);color:#2b1c00;border-radius:6px;margin:4px 8px 0}"
        ".cart{background:var(--c);color:var(--on);text-align:center;border-radius:10px;padding:8px;font-weight:700}",
        "<div class='shelf'><div>👟<b>کتونی</b></div><div>👜<b>کیف</b></div><div>⌚<b>ساعت</b></div></div>"
        "<div class='cart'>🛒 افزودن به سبد خرید</div><small>نمونه‌ی ویترین فروشگاه تو</small>",
    ),
    # کتابخانه: برگه‌ی پوشه و درخت فایل‌ها
    "uploader": (
        ":root{--c:#7a3fc4;--on:#fff;--bg:#f6f2fb;--card:#fff;--ink:#27163d;--mute:#6b5a85;--line:#e2d6f2;--tab:#ffcc4d}"
        "@media(prefers-color-scheme:dark){:root{--c:#bd91ff;--on:#1d0c35;--bg:#150e22;--card:#21172f;--ink:#f2eaff;--mute:#b9a9d3;--line:#3a2b52}}",
        "h2:before{width:22px;height:16px;border-radius:2px 6px 4px 4px;background:var(--tab)}"
        "dt{color:var(--c)}"
        ".tree div{padding:6px 10px;border-bottom:1px dashed var(--line)}"
        ".tree .l1{padding-inline-start:36px}.tree .l2{padding-inline-start:62px}",
        "<div class='tree'><div>📂 دانشگاه</div><div class='l1'>📂 ترم ۱</div><div class='l2'>📄 جزوه‌ی آناتومی.pdf</div>"
        "<div class='l2'>🎬 جلسه‌ی اول.mp4</div><div class='l1'>📁 ترم ۲</div></div><small>نمونه‌ی کتابخانه‌ی فایل</small>",
    ),
}


def _dl(items):
    return "<dl>" + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in items) + "</dl>"


def build(pid: str, title: str, price_text: str, bot_username: str = "") -> bytes:
    g = GUIDES[pid]
    e = html.escape
    colors, extra, mock = _THEMES[pid]
    faq = [
        ("باید برنامه‌نویسی بلد باشم؟", "نه. فقط در @BotFather یک ربات می‌سازی و توکنش را می‌فرستی."),
        ("سرور لازم دارم؟", "نه. ربات روی سرور ما اجرا می‌شود."),
        ("اطلاعاتم با بقیه قاطی می‌شود؟", "نه. هر ربات دیتابیس و ادمین جدا دارد."),
        ("مدت اشتراک چقدر است؟", "یک سال از روز ساخت، با امکان تمدید."),
    ]
    link = (f'<a class="btn" href="https://t.me/{e(bot_username)}?start=bot_{pid}">برگشت به ربات</a>'
            if bot_username else "")
    return f"""<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>راهنمای {e(title)}</title><style>{colors}{_CSS}{extra}</style></head><body><main>
<header><h1>{e(title)}</h1><p>{g['tagline']}</p>
<div class="mock">{mock}</div>
<div class="keys">{''.join(f'<span>{k}</span>' for k in g['keys'])}</div></header>
<h2>به درد چه کسی می‌خورد؟</h2><p>{g['fit']}</p>
<h2>کاربرانت چه کار می‌کنند؟</h2>{_dl(g['user'])}
<h2>تو به‌عنوان مدیر</h2>{_dl(g['admin'])}
<h2>بعد از ساخت، از کجا شروع کنی؟</h2><ol>{''.join(f'<li>{s}</li>' for s in g['start'])}</ol>
<h2>سؤال‌های پرتکرار</h2>{''.join(f'<details><summary>{q}</summary>{a}</details>' for q, a in faq)}
<div class="end">هزینه‌ی اشتراک یک‌ساله<b>{e(price_text)} تومان</b>
هر وقت آماده بودی، در ربات دکمه‌ی «ساخت همین ربات» را بزن.<br>{link}</div>
</main></body></html>""".encode("utf-8")
