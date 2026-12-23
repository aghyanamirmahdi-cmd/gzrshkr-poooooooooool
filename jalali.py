"""تبدیل و خواندن تاریخ شمسی. در دیتابیس تاریخ‌ها میلادی ذخیره می‌شوند و کاربر فقط شمسی می‌بیند و وارد می‌کند."""
import re
from datetime import date, timedelta
from typing import Optional, Tuple

def _gregorian_to_jalali_pure(gy: int, gm: int, gd: int) -> Tuple[int, int, int]:
    """تبدیل میلادی به شمسی بدون نیاز به کتابخانه (فقط اگر jdatetime نصب نباشد)."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + g_d_m[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd

def gregorian_to_jalali(gy: int, gm: int, gd: int) -> str:
    try:
        import jdatetime
        jd = jdatetime.date.fromgregorian(day=gd, month=gm, year=gy)
        return f"{jd.year}-{jd.month:02d}-{jd.day:02d}"
    except ImportError:
        jy, jm, jd = _gregorian_to_jalali_pure(gy, gm, gd)
        return f"{jy}-{jm:02d}-{jd:02d}"

def to_jalali(date_obj: date) -> str:
    return gregorian_to_jalali(date_obj.year, date_obj.month, date_obj.day)

def to_jalali_str(date_str: str) -> str:
    try:
        d = date.fromisoformat(date_str)
        return to_jalali(d)
    except Exception:
        return date_str

def jalali_datetime_str(value) -> str:
    """'YYYY-MM-DD[ HH:MM[:SS]]' میلادی → 'شمسی HH:MM'؛ مقدار نامعتبر همان‌طور برمی‌گردد."""
    s = str(value or "")
    try:
        d = date.fromisoformat(s[:10])
    except ValueError:
        return s
    return f"{to_jalali(d)} {s[11:16]}".strip()

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

def parse_jalali(text: str) -> Optional[date]:
    """تاریخ شمسی (مثل 1405-10-01 یا ۱۴۰۵/۱۰/۱) → date میلادی؛ اگر معتبر نبود None."""
    m = re.fullmatch(r"(1[34]\d\d)([-/])(\d{1,2})\2(\d{1,2})", (text or "").translate(_DIGITS).strip())
    if not m:
        return None
    jy, jm, jd = int(m[1]), int(m[3]), int(m[4])
    if not (1 <= jm <= 12 and 1 <= jd <= 31):
        return None
    wanted = f"{jy}-{jm:02d}-{jd:02d}"
    start = date(jy + 621, 3, 15) + timedelta(days=(jm - 1) * 30 + jd - 1)
    for i in range(30):
        d = start + timedelta(days=i)
        if to_jalali(d) == wanted:
            return d
    return None
