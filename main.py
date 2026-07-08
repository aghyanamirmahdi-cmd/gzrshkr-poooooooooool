# -*- coding: utf-8 -*-

import os
import threading

from bot_core import (
    bot,
    app,
    init_db,
    reminder_worker,
    register_core_handlers,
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

from quiz_module import QuizManager

# =========================
# نمونه‌سازی و راه‌اندازی سیستم کوییز
# =========================
quiz_mgr = QuizManager(
    bot=bot,
    db_exec=db_exec,
    set_state=set_state,
    get_state=get_state,
    clear_state=clear_state,
    is_admin_func=is_admin,
    is_allowed_func=is_allowed,
    user_link_func=user_link,
    admin_kb_func=admin_kb,
    main_menu_kb_func=main_menu_kb,
    today_str_func=today_str,
    dt_str_func=dt_str,
    now_func=now,
    safe_int_func=safe_int,
    normalize_text_func=normalize_text,
)
quiz_mgr.register_handlers()

# =========================
# ثبت هندلرهای اصلی (غیر از کوییز)
# =========================
register_core_handlers(bot, quiz_mgr)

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
    # ایجاد جداول دیتابیس (شامل جداول کوییز)
    init_db()

    # شروع ترد پس‌زمینه (یادآوری، بک‌آپ، محرومیت خودکار و ...)
    threading.Thread(target=reminder_worker, daemon=True).start()

    # شروع پالینگ ربات در ترد جداگانه
    threading.Thread(target=start_polling, daemon=True).start()

    # اجرای سرور Flask (برای نگهداری ربات در پلتفرم‌هایی مثل Render)
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
