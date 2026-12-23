# کتابخانه اپلودی هوشمند (uploader_bot)

ربات مستقل آپلود/دسته‌بندی فایل که از بخش «🤖 ساخت ربات من» (`bot_factory.py`) به‌عنوان یک محصول جدا، با قیمت پیش‌فرض **۱۰۰٬۰۰۰ تومان** فروخته می‌شود.

- اجرا (خودکار توسط `bot_factory`): `python -m uploader_bot.main` با متغیرهای `BOT_TOKEN`, `ADMIN_IDS` (مالک = خریدار), `DB_PATH`, `SUBSCRIPTION_START/END`, `MAIN_BOT_USERNAME`
- دیتابیس: SQLite جدا برای هر خریدار (`child_bots/<id>/uploader.db`) — بدون Postgres/Docker
- ماژول‌ها: `db.py` (داده/تنظیمات) · `core.py` (دسترسی و ارسال) · `user_ui.py` (کاربر) · `admin_ui.py` (پنل) · `guide.py` (راهنما) · `main.py` (ورود)
- قیمت: `bot_factory.PRODUCTS["uploader"]` (پیش‌فرض ۱۰۰۰۰۰) و تغییر از «💳 تنظیمات فروش ربات» در ربات اصلی
- افزودن محصول جدید: یک ورودی به `PRODUCTS` در `bot_factory.py` اضافه کن (emoji, title, price_key, default_price, cmd, db_name, features, after_create)
