# -*- coding: utf-8 -*-
"""
تحلیل هوشمند متنِ گزارش مطالعه (بدون وابستگی به تلگرام؛ قابل تست مستقل).

نمونه‌هایی که فهمیده می‌شوند:
  «۴.۵ ساعت، ۶۰ تست، ۳۰ صفحه، زیست و فیزیولوژی»
  «ساعت: 4:30  تست: 80  صفحه: 20  درس: شیمی، فیزیک  توضیح: امروز خسته بودم»
  «سه ساعت و نیم - ۴۰ تست»          «۹۰ دقیقه»
  «4.5 60 30 زیست»   (ترتیب: ساعت، تست، صفحه، بقیه = درس)
"""
import re

_DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_WORDS = {"یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,
          "یازده": 11, "دوازده": 12}
_W = "|".join(sorted(_WORDS, key=len, reverse=True))
N = r"(\d+(?:\.\d+)?)"


def normalize(t: str) -> str:
    t = (t or "").translate(_DIG).replace("٫", ".").replace("٬", "")
    t = t.replace("ي", "ی").replace("ك", "ک").replace("‌", " ").replace("‏", "")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)      # 1,500 → 1500
    t = re.sub(r"(?<=\d)[,،](?=\d)", ".", t)           # 4,5 → 4.5
    return t


def _cut(rest: str, m) -> str:
    return rest[:m.start()] + " " + rest[m.end():]


def parse_hours(text: str):
    """متن ساعت را به عدد (ساعت اعشاری) تبدیل می‌کند؛ نشد None. فقط خودِ مقدار (برای مرحله‌ی ساعت)."""
    t = normalize(text).strip()
    if not t:
        return None
    if re.fullmatch(N, t):
        return float(t)
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
    if m and int(m.group(2)) < 60:
        return int(m.group(1)) + int(m.group(2)) / 60
    res = _find_hours(t)
    return res[0] if res else None


def _find_hours(t: str):
    """(مقدار، match) یا None."""
    m = re.search(rf"(?<!\S)({_W})\s*(و\s*نیم)?\s*ساعت(?:ه)?(\s*و\s*نیم)?(?:\s*و\s*{N}\s*دقیقه)?", t)
    if m:
        extra = 0.5 if (m.group(2) or m.group(3)) else (float(m.group(4)) / 60 if m.group(4) else 0)
        return _WORDS[m.group(1)] + extra, m
    m = re.search(r"نیم\s*ساعت", t)
    if m:
        return 0.5, m
    m = re.search(rf"{N}\s*(?:ساعت(?:ه)?|h|hr|hrs|hours?)(?:\s*(?:و|and)?\s*{N}\s*(?:دقیقه|min|m)\b)?", t)
    if m:
        return float(m.group(1)) + (float(m.group(2)) / 60 if m.group(2) else 0), m
    m = re.search(rf"{N}\s*(?:دقیقه|min)\b", t)
    if m:
        return float(m.group(1)) / 60, m
    m = re.search(rf"(?:ساعت(?:\s*مطالعه)?|مطالعه)\s*[:=]?\s*(\d{{1,2}}):(\d{{2}})", t)
    if m and int(m.group(2)) < 60:
        return int(m.group(1)) + int(m.group(2)) / 60, m
    m = re.search(rf"(?:ساعت(?:\s*مطالعه)?|مطالعه)\s*[:=]?\s*{N}", t)
    if m:
        return float(m.group(1)), m
    m = re.search(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])", t)
    if m and int(m.group(2)) < 60:
        return int(m.group(1)) + int(m.group(2)) / 60, m
    return None


def parse_report_text(text: str) -> dict:
    """
    خروجی: دیکشنری با کلیدهای study_hours / tests_count / pages_count / subjects / notes (فقط آنچه پیدا شد)
    و کلید "_errors" (لیست پیام‌های خطا). اگر چیزی فهمیده نشود، دیکشنری خالی (بدون _errors) برمی‌گردد.
    """
    t = normalize(text).strip()
    out: dict = {}
    errors = []
    if not t:
        return out
    rest = t

    # توضیح و درس با برچسب (قبل از عددها؛ چون ممکن است داخلشان عدد باشد)
    m = re.search(r"(?:توضیح(?:ات)?|نکته|یادداشت|نوت)\s*[:：]\s*(.+)$", rest, re.S)
    if m:
        v = m.group(1).strip()
        if v and v != "-":
            out["notes"] = v[:1500]
        rest = rest[:m.start()]
    m = re.search(r"(?:درس(?:\s*ها)?|دروس|موضوع(?:ات)?)\s*[:：]\s*(.+)$", rest, re.S)
    if m:
        v = m.group(1).strip()
        if v and v != "-":
            out["subjects"] = _clean_subjects(v)
        rest = rest[:m.start()]

    # ساعت
    h = _find_hours(rest)
    if h:
        out["study_hours"] = round(h[0], 2)
        rest = _cut(rest, h[1])
    # تست
    m = re.search(rf"{N}\s*(?:تست(?:ی)?|سوال|سؤال)", rest) or re.search(rf"(?:تست|سوال|سؤال)\s*[:=]?\s*{N}", rest)
    if m:
        out["tests_count"] = int(float(m.group(1)))
        rest = _cut(rest, m)
    # صفحه
    m = (re.search(rf"{N}\s*(?:صفحه|صفحات|page|pages)", rest) or re.search(rf"{N}\s*ص(?!\S)", rest)
         or re.search(rf"(?:صفحه|صفحات)\s*[:=]?\s*{N}", rest))
    if m:
        out["pages_count"] = int(float(m.group(1)))
        rest = _cut(rest, m)

    # ترتیبی: «4.5 60 30 زیست» وقتی هیچ برچسب/واحدی نبود
    if not any(k in out for k in ("study_hours", "tests_count", "pages_count")):
        m = re.match(rf"\s*{N}(?:[\s,،\-/|]+{N})?(?:[\s,،\-/|]+{N})?(?=$|[\s,،\-/|]|[^\d.])", rest)
        if m and not re.match(r"\s*\d", rest[m.end():]):
            nums = [g for g in m.groups() if g is not None]
            keys = ["study_hours", "tests_count", "pages_count"]
            for k, v in zip(keys, nums):
                out[k] = float(v) if k == "study_hours" else int(float(v))
            rest = rest[m.end():]

    # باقی‌مانده = درس‌ها (اگر برچسب «درس:» نبود)
    if "subjects" not in out:
        left = re.sub(r"[\d.]+", " ", rest)
        left = re.sub(r"(?<!\S)(?:ساعت|ساعته|تست|صفحه|دقیقه|با|حدود|تقریبا|تقریباً|مطالعه|کردم|خوندم|زدم)(?!\S)", " ", left)
        left = _clean_subjects(left)
        if left and len(left) <= 200 and re.search(r"[^\W\d_]", left):
            out["subjects"] = left

    # اعتبارسنجی
    if "study_hours" in out and not (0 <= out["study_hours"] <= 24):
        errors.append("ساعت مطالعه باید بین ۰ تا ۲۴ باشد.")
        out.pop("study_hours")
    for k, label in (("tests_count", "تست"), ("pages_count", "صفحه")):
        if k in out and not (0 <= out[k] <= 100000):
            errors.append(f"تعداد {label} معتبر نیست.")
            out.pop(k)
    if not any(k in out for k in ("study_hours", "tests_count", "pages_count")) and not errors:
        return {}
    if errors:
        out["_errors"] = errors
    return out


def _clean_subjects(v: str) -> str:
    v = re.sub(r"\s*\n\s*", "، ", v.strip())
    v = re.sub(r"^و\s+|\s+و$", "", v)
    v = re.sub(r"\s+و\s+", "، ", v)
    v = re.sub(r"[\s,،:;\-–—|/]+$", "", re.sub(r"^[\s,،:;\-–—|/]+", "", v))
    v = re.sub(r"\s*[,،]\s*", "، ", v)
    v = re.sub(r"\s{2,}", " ", v)
    return v[:300]
