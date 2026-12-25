# -*- coding: utf-8 -*-
"""دانشنامه‌ی ربات: واژه + مترادف‌ها + توضیح. بدون سرویس بیرونی و بدون وابستگی به تلگرام.

دو منبع: فایل‌های data/knowledge/*.json و واژه‌هایی که ادمین با /learn یاد می‌دهد (دیتابیس).
فقط تطابقِ دقیق جواب می‌گیرد؛ شباهت فقط «منظورت ... بود؟» می‌شود
(«هیپرکالمی» و «هیپوکالمی» یک حرف فرق دارند ولی متضادند).
"""
import difflib
import glob
import html
import json
import os
import re

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "knowledge")
MAX_ANSWER = 3000
_source = lambda: []          # ردیف‌های دیتابیس: [(titles, answer)]
_files = None

_ASK_AFTER = (r"(?:یعنی (?:چی|چه)|چیه|چیست|چی هست|چی میشه|چه چیزی است|(?:رو|را) (?:برام )?(?:توضیح بده|تعریف کن)|"
              r"(?:رو )?توضیح میدی)")
_ASK_BEFORE = r"(?:تعریف|معنی|معنای|منظور از|توضیح بده)"


def set_source(loader):
    global _source
    _source = loader


def fold(text: str) -> str:
    """یکسان‌سازی نوشتار: ی/ک عربی، آ، همزه، اعراب، نیم‌فاصله، رقم‌ها و نشانه‌ها."""
    t = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", text or "")
    t = t.translate(str.maketrans("يكآأإؤۀة۰۱۲۳۴۵۶۷۸۹", "یکااااهه0123456789")).replace("\u200c", " ")
    return " ".join(re.sub(r"[^\w\s]|_", " ", t).lower().split())


def _key(text: str) -> str:
    return fold(text).replace(" ", "")          # «هم ایستایی» = «هم‌ایستایی» = «همایستایی»


def question_term(text: str):
    """واژه‌ای که درباره‌اش پرسیده شده، یا None اگر جمله سؤالِ تعریف نیست."""
    t = fold(text)
    for pattern in (rf"{_ASK_BEFORE} (.+?)(?: {_ASK_AFTER})?", rf"(.+?) {_ASK_AFTER}"):
        m = re.fullmatch(pattern, t)
        if m:
            return m.group(1).strip()
    return None


def _file_entries():
    global _files
    if _files is None:
        _files = []
        for path in sorted(glob.glob(os.path.join(DATA_DIR, "*.json"))):
            try:
                with open(path, encoding="utf-8") as f:
                    _files += [(e["titles"], e["answer"]) for e in json.load(f)]
            except Exception as e:
                print(f"[kb] {os.path.basename(path)}: {e!r}")
    return _files


def index() -> dict:
    """کلید → (عنوان اصلی، توضیح). آموخته‌های ادمین روی فایل‌ها اولویت دارند."""
    out = {}
    try:
        taught = list(_source())
    except Exception as e:
        print(f"[kb] db: {e!r}")
        taught = []
    for titles, answer in _file_entries() + taught:
        for title in titles:
            if _key(title):
                out[_key(title)] = (titles[0], answer)
    return out


def format_entry(entry) -> str:
    title, answer = entry
    return f"📖 <b>{html.escape(title)}</b>\n{html.escape(answer[:MAX_ANSWER])}"


def answer(text: str):
    """جواب دقیق: کلِ پیام یک عنوان است یا درباره‌ی یک عنوان پرسیده؛ وگرنه None."""
    if not text or len(text) > 200:
        return None
    data = index()
    for candidate in (text, question_term(text)):
        if candidate and _key(candidate) in data:
            return format_entry(data[_key(candidate)])
    return None


def suggest(text: str):
    """فقط برای سؤالِ تعریف: نزدیک‌ترین عنوان‌ها، بدون حدس زدنِ جواب."""
    term = question_term(text or "")
    if not term or len(_key(term)) < 4:
        return None
    data = index()
    titles = list(dict.fromkeys(data[k][0] for k in difflib.get_close_matches(_key(term), data, n=3, cutoff=0.75)))
    if not titles:
        return None
    return "منظورت کدومه؟ " + "، ".join(f"«{html.escape(x)}»" for x in titles) + "\nبنویس: <code>… چیه</code>"


def parse_lesson(text: str):
    """«واژه | مترادف = توضیح» → (titles, answer) یا None."""
    head, sep, body = (text or "").partition("=")
    titles = [x.strip() for x in head.split("|") if _key(x)]
    body = body.strip()
    if not sep or not titles or not body or len(body) > MAX_ANSWER or any(len(x) > 80 for x in titles):
        return None
    return titles, body
