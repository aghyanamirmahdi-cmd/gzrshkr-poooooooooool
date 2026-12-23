# -*- coding: utf-8 -*-
"""افزوده‌های کادویاب: پک کادو، غافلگیرم کن و یادآور مناسبت (تاریخ شمسی)."""
import json
import random
import re
from datetime import date, timedelta

from jalali import _gregorian_to_jalali_pure as to_j

from . import gift

MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
          "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
REMIND_DAYS = 7
MAX_REMINDERS = 10


def candidates(db, answers):
    """تا ۲۰ پیشنهاد اولِ رتبه‌بندی، با شناسه‌ی دسته."""
    items = []
    for offset in (0, 5, 10, 15):
        page = gift.recommend(db, **answers, limit=5, offset=offset)
        items += page["items"]
        if not page["has_more"]:
            break
    for item in items:
        row = db.one("SELECT category_id FROM products WHERE id=?", (item["product_id"],))
        item["category_id"] = row["category_id"] if row else None
    return items


def build_pack(items, budget=None, size=3):
    """۲ تا ۳ کالا که جمعشان در بودجه باشد؛ اول از دسته‌های متفاوت."""
    for start in range(len(items)):
        pack, total = [], 0
        for distinct in (True, False):
            for item in items[start:]:
                if len(pack) == size or item in pack:
                    continue
                if distinct and item["category_id"] in [p["category_id"] for p in pack]:
                    continue
                if budget is not None and total + item["display_price"] > budget:
                    continue
                pack.append(item)
                total += item["display_price"]
        if len(pack) >= 2:
            return pack, total
    return [], 0


def surprise(items, previous=None):
    pool = [i for i in items[:10] if i["product_id"] != previous] or items[:1]
    return random.choice(pool) if pool else None


def parse_reminder(text):
    """«مامان ۱۵ مهر» یا «مامان 7/15» → (نام، ماه، روز)."""
    raw = " ".join(str(text or "").translate(gift._DIGITS).replace("‌", " ").split())
    m = re.fullmatch(r"(.+?)[\s\-،:]+(\d{1,2})\s*(?:/\s*(\d{1,2})|\s(%s))" % "|".join(MONTHS), raw)
    if not m:
        return None
    name = m.group(1).strip(" -،:")
    if m.group(4):
        month, day = MONTHS.index(m.group(4)) + 1, int(m.group(2))
    else:
        month, day = int(m.group(2)), int(m.group(3))
    top = 31 if month <= 6 else 30
    if not (1 <= month <= 12 and 1 <= day <= top and 1 <= len(name) <= 40):
        return None
    return name, month, day


def add_reminder(db, uid, name, month, day, answers):
    if db.one("SELECT COUNT(*) c FROM gift_reminders WHERE user_id=?", (uid,))["c"] >= MAX_REMINDERS:
        return False
    db.execute("INSERT INTO gift_reminders(user_id,name,month,day,answers,sent_year) VALUES(?,?,?,?,?,0)",
               (uid, name, month, day, json.dumps(answers, ensure_ascii=False)))
    return True


def due(db, today=None):
    """(ردیف، روز مانده، سال شمسیِ مناسبت) برای مناسبت‌های ۷ روز آینده که هنوز خبر داده نشده."""
    today = today or date.today()
    upcoming = {}
    for left in range(REMIND_DAYS + 1):
        d = today + timedelta(days=left)
        year, month, day = to_j(d.year, d.month, d.day)
        upcoming[(month, day)] = (left, year)
    result = []
    for row in db.all("SELECT * FROM gift_reminders"):
        hit = upcoming.get((row["month"], row["day"]))
        if hit and row["sent_year"] != hit[1]:
            result.append((dict(row), *hit))
    return result
