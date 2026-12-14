# -*- coding: utf-8 -*-

import os
from zoneinfo import ZoneInfo

# توکن ربات – حتماً در محیط‌متغیر تنظیم شود
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is not set")

# لیست آیدی عددی ادمین‌ها (با کاما جدا شوند)
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

# منطقه زمانی تهران
TZ = ZoneInfo("Asia/Tehran")

# مسیر فایل دیتابیس
DB_PATH = os.getenv("DB_PATH", "study_reports.db")

# تنظیمات کانال اجباری
DEFAULT_REQUIRED_CHANNEL = os.getenv("REQUIRED_CHANNEL", "").strip()
DEFAULT_REQUIRED_CHANNEL_LINK = os.getenv("REQUIRED_CHANNEL_LINK", "").strip()

# مدت محرومیت خودکار (روز)
DEFAULT_AUTO_BAN_DAYS = int(os.getenv("AUTO_BAN_DAYS", "14") or "14")

# محرومیت خودکار پس از چند روز پیاپی گزارش‌ندادن (پیش‌فرض ۷ روز)
DEFAULT_AUTOBAN_AFTER_DAYS = int(os.getenv("AUTOBAN_AFTER_DAYS", "7") or "7")

# بازه‌ی انتخاب روز گزارش: چند روز گذشته و چند روز آینده (پیش‌فرض ۷ و ۷)
DEFAULT_REPORT_BACK_DAYS = int(os.getenv("REPORT_BACK_DAYS", "7") or "7")
DEFAULT_REPORT_AHEAD_DAYS = int(os.getenv("REPORT_AHEAD_DAYS", "7") or "7")

# کانال تنبیه (اختیاری)
PUNISHMENT_CHANNEL = os.getenv("PUNISHMENT_CHANNEL", "").strip()
PUNISHMENT_CHANNEL_LINK = os.getenv("PUNISHMENT_CHANNEL_LINK", "").strip()

# تعداد آیتم در هر صفحه برای لیست محرومان
BANNED_PAGE_SIZE = 8

# گروه بک‌آپ: آیدی عددی گروه (مثل -1001234567890). بک‌آپ‌ها اینجا ارسال و پین می‌شوند
# و موقع هر بار روشن شدن ربات، آخرین پین خوانده و ادغام می‌شود.
# حتماً در محیط‌متغیر ست شود تا با پاک شدن دیتابیس هم گروه فراموش نشود.
BACKUP_CHAT_ID = os.getenv("BACKUP_CHAT_ID", "").strip()

# گروه اعلان کاربران جدید (آیدی عددی گروه). اطلاعات هر کاربر تازه‌استارت‌کرده اینجا می‌آید
# و ادمین VIP یا رایگان بودنش را مشخص می‌کند. با دستور /setaccessgroup در گروه هم تنظیم می‌شود.
ACCESS_CHAT_ID = os.getenv("ACCESS_CHAT_ID", "").strip()

# آیدی پشتیبانی که کاربرِ تمام‌شده‌ی دوره رایگان برای VIP شدن به آن پیام می‌دهد
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@SWMCADMIN").strip() or "@SWMCADMIN"
