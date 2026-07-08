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
DEFAULT_AUTO_BAN_DAYS = int(os.getenv("AUTO_BAN_DAYS", "7") or "7")

# کانال تنبیه (اختیاری)
PUNISHMENT_CHANNEL = os.getenv("PUNISHMENT_CHANNEL", "").strip()
PUNISHMENT_CHANNEL_LINK = os.getenv("PUNISHMENT_CHANNEL_LINK", "").strip()

# تعداد آیتم در هر صفحه برای لیست محرومان
BANNED_PAGE_SIZE = 8
