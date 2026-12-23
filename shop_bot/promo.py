# -*- coding: utf-8 -*-
"""پیام تبلیغاتیِ هدایت‌شونده برای مدیر فروشگاه: کل فروشگاه، کادویاب، هر دسته و هر محصول."""
from telebot import types

import promo


# (دکمه، تیتر، معرفی، ویژگی‌ها، متن لینک، دکمه‌ی داخل ربات، قالب پیش‌فرض)
FEATURES = {
    "search": ("🔎 جستجو", "دنبال چی هستی؟", "اسم محصول رو بنویس و پیداش کن.", ["🔎 جستجوی مستقیم در چت"], "جستجوی محصول", "sh:search", 3),
    "cats": ("🗂 دسته‌بندی‌ها", "همه‌چیز سر جای خودش", "محصولات رو دسته‌به‌دسته ببین.", ["🗂 مرور دسته‌ها"], "دیدن دسته‌ها", "sh:cats", 16),
    "cart": ("🧺 سبد خرید", "انتخاب کن، یک‌جا بخر", "چند محصول رو در سبد جمع کن.", ["🧺 سبد خرید داخل تلگرام"], "دیدن سبد خرید", "sh:cart", 6),
    "coupon": ("🏷 کد تخفیف", "کد تخفیف داری؟", "محصول رو به سبد اضافه کن و «کد تخفیف» رو بزن.", ["🏷 اعمال کد در سبد خرید"], "رفتن به سبد خرید", "sh:cart", 14),
    "orders": ("📦 سفارش‌ها", "سفارشت کجاست؟", "وضعیت سفارش‌هات رو خودت ببین.", ["📦 پیگیری سفارش"], "سفارش‌های من", "sh:orders", 12),
    "support": ("💬 پشتیبانی", "سؤالی داری؟", "همین‌جا به فروشگاه پیام بده.", ["💬 پاسخ در همین چت"], "پیام به پشتیبانی", "sh:support", 13),
    "ai": ("🤖 دستیار خرید", "نمی‌دونی چی بخری؟", "نیاز و بودجه‌ات رو بنویس تا دستیار پیشنهاد بده.", ["🤖 دستیار هوشمند خرید"], "امتحان دستیار خرید", "sh:ai", 23),
    "best": ("🏆 پرفروش‌ها", "بقیه چی می‌خرن؟", "فهرست پرفروش‌های فروشگاه.", ["🏆 مرتب بر اساس فروش"], "دیدن پرفروش‌ها", "sh:quick:best", 11),
    "sale": ("🏷 تخفیف‌دارها", "یه سر به تخفیف‌ها بزن", "محصولات تخفیف‌دار در یک فهرست.", ["🏷 مرتب بر اساس تخفیف"], "دیدن تخفیف‌ها", "sh:quick:sale", 21),
    "new": ("🆕 جدیدها", "تازه چی رسیده؟", "جدیدترین محصولات فروشگاه.", ["🆕 تازه‌ترین‌ها"], "دیدن جدیدها", "sh:quick:new", 20),
    "cheap": ("💰 به‌صرفه‌ها", "با بودجه‌ی کم", "محصولات به ترتیب قیمت.", ["💰 از ارزان‌ترین"], "دیدن به‌صرفه‌ها", "sh:quick:cheap", 1),
}
DEFAULT_STYLE = {"shop": 0, "gift": 22, **{f"x_{k}": v[6] for k, v in FEATURES.items()}}


def picker(db):
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("🏬 کل فروشگاه", callback_data="ad:shop"),
           types.InlineKeyboardButton("🎁 کادویاب", callback_data="ad:gift"))
    kb.add(*[types.InlineKeyboardButton(v[0], callback_data=f"ad:x_{k}") for k, v in FEATURES.items()])
    for r in db.all("SELECT id,title FROM categories WHERE active=1 ORDER BY sort_order,id LIMIT 20"):
        kb.add(types.InlineKeyboardButton(f"🗂 {r['title'][:45]}", callback_data=f"ad:c_{r['id']}"))
    for r in db.all("SELECT id,title FROM products WHERE active=1 ORDER BY id DESC LIMIT 20"):
        kb.add(types.InlineKeyboardButton(f"🛍 {r['title'][:45]}", callback_data=f"ad:p_{r['id']}"))
    return kb


def content(db, key):
    """(تیتر، معرفی، ویژگی‌ها، متن لینک) یا None اگر مورد دیگر وجود ندارد."""
    shop = db.setting("shop_name") or "فروشگاه ما"
    if key == "shop":
        return (shop, "خرید راحت، همین‌جا توی تلگرام.",
                ["🗂 دسته‌بندی محصولات", "🛒 سبد خرید", "📦 پیگیری سفارش"], "ورود به فروشگاه")
    if key == "gift":
        return ("دنبال کادو می‌گردی؟", f"کادویاب {shop} کمکت می‌کنه انتخاب کنی.",
                ["🎁 پیشنهاد هدیه متناسب با سلیقه"], "پیدا کردن کادو")
    if key.startswith("x_") and key[2:] in FEATURES:
        _, title, intro, features, cta, _, _ = FEATURES[key[2:]]
        return title, f"{intro}\n\n🧪 امتحانش کن: لینک رو بزن.", features + [f"🏬 {shop}"], cta
    kind, _, num = key.partition("_")
    if not num.isdigit() or kind not in ("c", "p"):
        return None
    table = "categories" if kind == "c" else "products"
    row = db.one(f"SELECT * FROM {table} WHERE id=? AND active=1", (int(num),))
    if not row:
        return None
    if kind == "c":
        return (row["title"], f"تازه‌ترین‌های این دسته در {shop}.", ["🛒 انتخاب و خرید آنلاین"], "دیدن محصولات")
    intro = (row["description"] or "").strip()
    return (row["title"], intro[:250] + ("…" if len(intro) > 250 else ""), [f"🏬 {shop}"], "دیدن و خرید")


def build(db, key, username, style=None):
    """(متن، کیبورد) یا None."""
    data = content(db, key)
    if not data:
        return None
    title, intro, features, cta = data
    link = f"https://t.me/{username}?start={key}"
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton(f"🚀 {cta}", url=link))
    return promo.card(title, intro, features, link, cta, style=DEFAULT_STYLE.get(key, 0) if style is None else style), kb
