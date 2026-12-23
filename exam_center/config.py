# -*- coding: utf-8 -*-
"""تنظیمات مرکز آزمون — همه با متغیر محیطی قابل تغییرند."""
import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


# آدرس HTTPS عمومی مینی‌اپ (حتماً HTTPS؛ تلگرام HTTP را قبول نمی‌کند)
# مثال: https://my-bot.onrender.com/exam/
WEBAPP_URL = os.getenv("EXAM_WEBAPP_URL", "").strip()
# روی Render اگر تنظیم نشده باشد، از آدرس خود سرویس ساخته می‌شود
if not WEBAPP_URL and os.getenv("RENDER_EXTERNAL_URL"):
    WEBAPP_URL = os.environ["RENDER_EXTERNAL_URL"].rstrip("/") + "/exam/"

# حداکثر عمر initData (ثانیه). ۲۴ ساعت = پیش‌فرض پیشنهادی مستندات تلگرام برای جلوگیری از replay
INITDATA_MAX_AGE = _int("EXAM_INITDATA_MAX_AGE", 86400)

# زمان پیش‌فرض هر سوال (ثانیه) برای آزمون دلخواه
SECONDS_PER_QUESTION = _int("EXAM_SECONDS_PER_QUESTION", 72)

# مهلت اضافه (ثانیه) برای تأخیر شبکه هنگام ذخیره/پایان در لحظه‌ی آخر
DEADLINE_GRACE_SEC = _int("EXAM_DEADLINE_GRACE_SEC", 5)

# مهلت حالت تمرینی (بدون تایمر نمایشی؛ بعد از این مدت خودکار بسته می‌شود)
PRACTICE_DURATION_SEC = _int("EXAM_PRACTICE_DURATION_SEC", 86400)

# گزینه‌های تعداد سوال در آزمون دلخواه
COUNT_OPTIONS = [10, 20, 30, 50, 100, 150]

# نمره‌ی منفی: هر ۳ غلط = ۱ درست (۰ = غیرفعال). مقدار پیش‌فرض: غیرفعال
NEGATIVE_MARKING = os.getenv("EXAM_NEGATIVE_MARKING", "0") == "1"

# سکه: به ازای هر پاسخ درست + پاداش درصد بالا + سقف روزانه
COINS_PER_CORRECT = _int("EXAM_COINS_PER_CORRECT", 1)
COINS_BONUS_80 = _int("EXAM_COINS_BONUS_80", 5)       # درصد ≥ ۸۰
COINS_BONUS_100 = _int("EXAM_COINS_BONUS_100", 10)    # درصد = ۱۰۰ (به‌جای بونوس ۸۰)
COINS_DAILY_CAP = _int("EXAM_COINS_DAILY_CAP", 100)
# آزمون‌های بسیار کوتاه یا کم‌پاسخ سکه نمی‌دهند (ضد تقلب/فارمینگ)
COINS_MIN_ANSWERED = _int("EXAM_COINS_MIN_ANSWERED", 5)

# سقف لغو آزمون در روز (تمرین حساب نمی‌شود)؛ جلوی «ببین، لغو کن، دوباره شروع کن» را می‌گیرد
CANCEL_DAILY_CAP = _int("EXAM_CANCEL_DAILY_CAP", 3)

# تعداد ردیف‌های جدول رتبه‌بندی هفتگی
LEADERBOARD_SIZE = _int("EXAM_LEADERBOARD_SIZE", 10)

# تبدیل سکه به موجودی کیف پول ربات (هر سکه چند واحد؟). ۰ = غیرفعال (پیش‌فرض امن)
WALLET_PER_COIN = _int("EXAM_WALLET_PER_COIN", 0)

# محدودیت نرخ (تعداد در پنجره‌ی ۶۰ ثانیه)
RL_START_PER_MIN = _int("EXAM_RL_START_PER_MIN", 6)
RL_SAVE_PER_MIN = _int("EXAM_RL_SAVE_PER_MIN", 150)
RL_READ_PER_MIN = _int("EXAM_RL_READ_PER_MIN", 90)
RL_FINISH_PER_MIN = _int("EXAM_RL_FINISH_PER_MIN", 10)
RL_AUTHFAIL_PER_MIN = _int("EXAM_RL_AUTHFAIL_PER_MIN", 15)   # بر اساس IP

# تعداد پراکسی معتبر جلوی برنامه (Render = 1). ۰ = به X-Forwarded-For اعتماد نکن
TRUST_PROXY_HOPS = _int("EXAM_TRUST_PROXY_HOPS", 1)

# حداکثر اندازه‌ی بدنه‌ی درخواست (بایت)
MAX_BODY_BYTES = 64 * 1024

# اختلاف ساعت محلی (تهران، بدون DST) برای محاسبه‌ی «امروز» در سقف سکه‌ی روزانه
DAY_OFFSET_SEC = _int("EXAM_DAY_OFFSET_SEC", 12600)
