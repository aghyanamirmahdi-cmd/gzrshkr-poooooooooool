# -*- coding: utf-8 -*-

import os
import threading

from bot_core import (
    bot,
    app,
    init_db,
    reminder_worker,
    restore_from_group_pin,
    register_core_handlers,
    register_group_command_guard,
    setup_admin_menu,
    setup_default_menu,
    register_membership_handlers,
    db_exec,
    set_state,
    get_state,
    clear_state,
    is_admin,
    is_allowed,
    user_link,
    admin_kb,
    main_menu_kb,
    today_str,
    dt_str,
    now,
    safe_int,
    normalize_text,
)

from bot_core import IS_CHILD_BOT
import bot_factory

# محافظ دستورات گروه: باید قبل از ثبت بقیه‌ی هندلرها باشد تا اولویت داشته باشد
register_group_command_guard(bot)
# بعد از آپدیت: تا کاربر استارت نزند، فقط پیام «ربات آپدیت شده» (قبل از بقیه‌ی هندلرها)
import update_gate
from config import DB_PATH
update_gate.install(bot, DB_PATH)
register_membership_handlers(bot)
# ادمین‌های کمکی و دسترسی بخش‌به‌بخش
import staff
staff.register(bot)
# دکمه‌های مخفی‌شده توسط ادمین: باید قبل از هندلرهای بخش‌ها باشد
import button_visibility
button_visibility.register(bot)
# حامی مطالعاتی (والدین): قبل از /start عمومی و هندلرهای دیگرِ مخاطب
import parent_support
parent_support.register(bot)

# بخش «ساخت ربات من» (فقط در ربات اصلی؛ قبل از هندلرهای عمومی ثبت می‌شود تا اولویت داشته باشد)
if not IS_CHILD_BOT:
    import seller_verify
    seller_verify.register_handlers(bot)
    bot_factory.register_factory_handlers(bot)
    # کیف پول کاربران (فقط ربات مادر)
    import wallet
    wallet.register_wallet_handlers(bot)
    # مدال‌های کاربران (فقط ربات مادر؛ بعد از کیف پول چون فروش مدال به کیف پول واریز می‌شود)
    import medals
    medals.register_medal_handlers(bot)
    # هدیه‌ها (فقط ربات مادر؛ بعد از کیف پول و مدال چون جایزه‌هایش به آن‌ها می‌رود)
    import gifts
    gifts.register_gift_handlers(bot)
    # مرکز آزمون (مینی‌اپ تلگرام): API روی همان Flask، دکمه‌ی منو و اعلان نتیجه. قبل از هندلرهای عمومی ثبت می‌شود.
    from exam_center import register_exam_center
    register_exam_center(app, bot)
    # فروشگاه‌ها از همین سرور مادر میزبانی می‌شوند؛ ربات‌های فرزند وب‌سرور عمومی ندارند.
    from shop_bot.web import register_shop_web
    register_shop_web(app)
    # لیگ مسابقه در کانال/گروه (فقط ربات مادر؛ قبل از هندلرهای عمومی)
    import league
    league.register(bot)

# تایمر، هدف ماه و کارنامه‌ی سایت (فقط ربات مادر؛ قبل از هندلرهای عمومی /start)
if not IS_CHILD_BOT:
    import site_sync
    site_sync.register(bot)
    import site_api
    site_api.register(bot)

# گزارش مصرف حافظه (/mem)
if not IS_CHILD_BOT:
    import mem_report
    mem_report.register(bot)

# یادآور پیامکی و تکلیف (ربات مادر و ربات‌های ساخته‌شده)
import sms_reminder
sms_reminder.register_handlers(bot)

# =========================
# ثبت هندلرهای اصلی 
# =========================
register_core_handlers(bot)

# =========================
# مسیر روت برای وضعیت سرویس
# =========================
@app.route("/")
def home():
    return "ربات مطالعه فعال است ✅", 200

# =========================
# شروع دریافت پیام‌های تلگرام
# =========================
def start_polling():
    bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)

# =========================
# اجرای ربات و سرور Flask
# =========================
if __name__ == "__main__":
    # خبر دادن خطاها به ادمین در پیوی
    import admin_alert
    from bot_core import ADMIN_IDS
    admin_alert.install(bot, ADMIN_IDS)

    # ایجاد جداول دیتابیس
    init_db()
    if not IS_CHILD_BOT:
        bot_factory.init_tables()
        wallet.init_tables()
        medals.init_tables()
        gifts.init_tables()

    # خواندن آخرین بک‌آپ پین‌شده‌ی گروه و ادغام با اطلاعات فعلی (قبل از شروع ترد‌ها)
    restore_from_group_pin()

    # بانک سوال: فایل‌های پوشه‌ی data/ وارد می‌شوند (بعد از بازیابی، تا شناسه‌ی سوال‌ها با کارنامه‌ها یکی بماند)
    if not IS_CHILD_BOT:
        try:
            from exam_center.autoload import load_question_files
            load_question_files()
        except Exception as e:
            print(f"⚠️ واردکردن سوال‌های مرکز آزمون ناموفق: {e}")

    # رمزگذاری توکن‌ها (فقط اگر TOKEN_ENC_KEY تنظیم باشد). باید بعد از بازیابی از پین و قبل از بک‌آپ بعدی/اجرای فرزندها باشد
    if not IS_CHILD_BOT:
        try:
            bot_factory.migrate_tokens()
        except Exception as e:
            print(f"⚠️ مهاجرت رمزگذاری توکن ناموفق: {e}")

    # لیگ مسابقه: جدول‌ها، مسابقه‌های باز و ترد زمان‌بندی (بعد از بارگذاری سؤال‌ها)
    if not IS_CHILD_BOT:
        league.start()

    # شروع ترد پس‌زمینه (یادآوری، بک‌آپ، محرومیت خودکار و ...)
    threading.Thread(target=reminder_worker, daemon=True).start()
    sms_reminder.start_worker()

    # منوی ☰: پیش‌فرض برای همه، نسخه‌ی کامل برای ادمین‌ها (منوی بقیه با اولین تعاملشان تنظیم می‌شود)
    def _menus():
        setup_default_menu(bot)
        for a in ADMIN_IDS:
            setup_admin_menu(bot, a)
    threading.Thread(target=_menus, daemon=True).start()

    if IS_CHILD_BOT:
        # ربات ساخته‌شده: بدون وب‌سرور؛ polling در ترد اصلی
        start_polling()
    else:
        # اجرای دوباره‌ی ربات‌های ساخته‌شده و نگهبان آن‌ها
        bot_factory.start_supervisor()

        # تحویل خودکار پرداخت‌های درگاه سایت
        site_api.start()

        # شروع پالینگ ربات در ترد جداگانه
        threading.Thread(target=start_polling, daemon=True).start()

        # اجرای سرور Flask (برای نگهداری ربات در پلتفرم‌هایی مثل Render)
        port = int(os.environ.get("PORT", 10000))
        app.run(host="0.0.0.0", port=port)
