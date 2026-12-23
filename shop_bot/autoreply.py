# -*- coding: utf-8 -*-
"""Rule based auto reply helpers (no Telegram calls, no external service).

It only reads data and talks. Approving receipts stays with the admin.
"""
import hashlib
import json
import re
import threading
import time
from difflib import get_close_matches

from .service import VISIBLE

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHARS = str.maketrans({"ي": "ی", "ك": "ک", "\u200c": " ", "أ": "ا", "إ": "ا"})

# Policy questions: the bot never invents an answer. The admin writes it once;
# until then the question goes to the admin.
TOPICS = {
    "delivery": ("زمان تحویل", ("چند روزه", "چند روز طول", "کی ارسال", "کی میفرستید", "زمان ارسال", "زمان تحویل", "چقدر طول", "کی به دستم")),
    "return": ("مرجوعی و تعویض", ("مرجوع", "مرجوعی", "تعویض", "عوض کنم", "پس بدم", "پس بدهم", "پس گرفتن")),
    "warranty": ("ضمانت و اصالت", ("ضمانت", "گارانتی", "اصل", "اورجینال", "اصالت", "تقلبی")),
    "cod": ("پرداخت در محل", ("پرداخت در محل", "درب منزل", "حضوری پرداخت")),
    "installment": ("خرید اقساطی", ("اقساط", "اقساطی", "قسطی", "قسط", "چکی")),
    "visit": ("مراجعه حضوری", ("حضوری", "شعبه", "مغازه", "آدرس فروشگاه", "آدرستون", "کجا هستید", "کجایین")),
    "size": ("راهنمای سایز", ("راهنمای سایز", "جدول سایز", "سایزبندی", "سایز بندی", "چه سایزی")),
    "giftwrap": ("بسته بندی هدیه", ("کادو پیچ", "کادوپیچ", "بسته بندی هدیه", "بسته بندی کادو")),
    "wholesale": ("خرید عمده", ("عمده", "همکاری", "نمایندگی", "تعداد بالا")),
}

INTENTS = (
    ("human", ("پشتیبان", "پشتیبانی", "اپراتور", "مدیر", "ادمین", "شکایت", "خراب", "اشتباه فرستادید", "نرسیده", "کلاهبرداری")),
    ("cancel", ("لغو سفارش", "کنسل", "کنسلی", "منصرف", "لغوش")),
    ("order", ("سفارشم", "سفارش من", "سفارشام", "پیگیری", "رهگیری", "مرسوله", "بسته ام", "بستم", "کی میرسه", "فیشم", "وضعیت سفارش")),
    ("howto", ("چطور سفارش", "چجوری سفارش", "چطوری سفارش", "چگونه سفارش", "چطور بخرم", "چجوری بخرم", "چطوری بخرم", "نحوه خرید", "نحوه سفارش", "میخوام سفارش بدم")),
    ("cart", ("سبد خرید", "سبدم")),
    ("payment", ("شماره کارت", "کارت به کارت", "واریز", "پرداخت", "فیش", "حساب")),
    ("shipping", ("ارسال", "پست", "پیک", "کرایه", "هزینه حمل", "شهرستان")),
    ("coupon", ("کد تخفیف", "کوپن")),
    ("discount", ("تخفیف", "حراج", "آف")),
    ("gift", ("هدیه", "کادو", "سوغاتی")),
    ("best", ("پرفروش", "پرفروشترین", "محبوب", "پیشنهاد", "چی بخرم")),
    ("newest", ("جدید", "جدیدترین", "تازه")),
    ("cheap", ("ارزان", "ارزون", "ارزانترین", "ارزونترین", "اقتصادی")),
    ("catalog", ("محصولات", "محصولاتتون", "لیست", "کاتالوگ", "دسته بندی", "چی دارید", "چی دارین", "چیا دارید", "چیا دارین", "چی میفروشید", "منو")),
    ("about", ("درباره", "تماس", "ساعت کاری")),
    ("howareyou", ("خوبی", "خوبین", "خوبید", "چطوری", "حالت چطوره")),
    ("bot", ("ربات هستی", "آدمی", "تو کی هستی", "شما کی هستید")),
    ("greet", ("سلام", "درود", "وقت بخیر", "صبح بخیر", "شب بخیر", "های", "hi", "hello")),
    ("thanks", ("ممنون", "مرسی", "تشکر", "دمت گرم", "سپاس", "خداحافظ", "خدانگهدار")),
)
_STOP = {"سلام", "قیمت", "چند", "چنده", "دارید", "دارین", "هست", "موجود", "موجوده", "میخوام",
         "میخواستم", "لطفا", "از", "به", "با", "تا", "من", "ما", "که", "چه", "چی", "دارم", "کنم", "است", "برای", "این", "اون", "شما", "یک", "رو", "آیا", "چقدر", "چقدره", "ممنون"}


def normalize(text):
    text = str(text or "").translate(_CHARS).translate(_DIGITS).lower()
    # keep the decimal point of «۱.۵» / «۱/۵» / «۱٫۵»; all other punctuation is a space
    text = re.sub(r"(?<=\d)[./٫](?=\d)", ".", text)
    text = " ".join(re.sub(r"(?<!\d)\.|\.(?!\d)|[^\w\s.]", " ", text).split())
    text = re.sub(r"([^\W\d_])\1{2,}", r"\1", text)  # «سلاااام»
    text = re.sub(r"(?<!\S)(ن?می) (?=\S)", r"\1", text)  # «می فرستید»
    # «کفش‌ها» must stay one word, or its «ها/های» reads as the greeting «های»
    return re.sub(r"(?<=\S\S) (هاتون|هاشون|هایی|های|ها|تون|شون)(?!\S)", r"\1", text)


# Spoken and Latin-letter spellings. Only the customer's message goes through this,
# never a product title.
_SPOKEN = {"میخام": "میخوام", "میخاستم": "میخواستم", "چقد": "چقدر", "چقده": "چقدره", "قیمتاش": "قیمتش",
           "قیمتا": "قیمت", "چنده اش": "چنده", "تخفیفی": "تخفیف", "دارن": "دارید", "داری": "دارید",
           "بفرستین": "بفرستید", "میفرستین": "میفرستید", "هزینش": "هزینه", "ارسالش": "ارسال",
           "موجوده": "موجود", "مرجوعش": "مرجوع", "ادمینتون": "ادمین"}
_FINGLISH = {"salam": "سلام", "slm": "سلام", "gheymat": "قیمت", "ghimat": "قیمت", "gheymatesh": "قیمتش",
             "chande": "چنده", "chand": "چند", "mojood": "موجود", "mojod": "موجود", "darid": "دارید",
             "darin": "دارین", "ersal": "ارسال", "takhfif": "تخفیف", "sefaresh": "سفارش",
             "sefareshe": "سفارش", "sefaresham": "سفارشم", "peygiri": "پیگیری", "shomare": "شماره",
             "kart": "کارت", "mamnon": "ممنون", "mamnoon": "ممنون", "merci": "مرسی", "mersi": "مرسی",
             "mikham": "میخوام", "hazine": "هزینه", "rang": "رنگ", "size": "سایز", "poshtiban": "پشتیبان"}


def understand(message):
    """normalize() plus the customer's own way of writing."""
    words = [_FINGLISH.get(w, w) for w in normalize(message).split()]
    return " ".join(_SPOKEN.get(w, w) for w in words)


def has(text, phrase):
    """Whole-word match, so «پست» does not fire inside «پوست» or «پستانک»."""
    return f" {normalize(phrase)} " in f" {text} "


def intents(text):
    """Every intent in the message, most important first; small typos are forgiven."""
    found = [name for name, words in INTENTS if any(has(text, w) for w in words)]
    if found or topic(text):
        return found
    tokens = [w for w in text.split() if len(w) >= 5 and w not in _STOP and w != "سفارش"]  # «سفارش» alone is not «سفارشم»
    return [name for name, words in INTENTS
            if any(get_close_matches(t, [w for w in words if " " not in w and len(w) >= 5], 1, 0.8)
                   for t in tokens)]


def intent(text):
    return next(iter(intents(text)), "")


def topics(text):
    return [key for key, (_, words) in TOPICS.items() if any(has(text, w) for w in words)]


def topic(text):
    return next(iter(topics(text)), "")


def price_limit(text):
    """«زیر ۵۰۰ هزار» / «تا 2 میلیون» -> amount in toman, else None."""
    m = re.search(r"(?:^| )(?:زیر|تا|کمتر از|حداکثر) (\d[\d .]*) ?(هزار|میلیون|تومان|تومن)", text)
    if not m:
        return None
    number = m.group(1).replace(" ", "").rstrip(".")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", number) and m.group(2) in ("تومان", "تومن"):
        number = number.replace(".", "")  # 500.000 تومان
    try:
        value = float(number)
    except ValueError:
        return None
    return int(round(value * {"هزار": 1000, "میلیون": 1000000}.get(m.group(2), 1)))


def stem(word):
    for suffix in ("هاتون", "هاشون", "هایی", "های", "ها", "تون", "تان", "شون"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 2:
            return word[:-len(suffix)]
    return word


def parse_hours(raw):
    """'9-13, 16:30-22' -> '09:00-13:00,16:30-22:00'. '24' means always."""
    raw = str(raw or "").translate(_DIGITS).replace("تا", "-").replace("،", ",").strip()
    if raw == "24":
        return "00:00-24:00"
    ranges = []
    for part in raw.split(","):
        m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*", part)
        if not m:
            raise ValueError("bad hours")
        h1, m1, h2, m2 = (int(x or 0) for x in m.groups())
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if m1 > 59 or m2 > 59 or start >= 1440 or end > 1440 or start == end:
            raise ValueError("bad hours")
        ranges.append(f"{h1:02d}:{m1:02d}-{h2:02d}:{m2:02d}")
    return ",".join(ranges)


def in_hours(hours, now):
    minute = now.hour * 60 + now.minute
    for part in filter(None, str(hours).split(",")):
        start, end = (int(x[:2]) * 60 + int(x[3:]) for x in part.split("-"))
        # end < start: the window passes midnight, e.g. 22:00-02:00
        if (start <= minute < end) if start < end else (minute >= start or minute < end):
            return True
    return False


# -------------------------------------------------------------- follow ups
_ASPECTS = {"قیمت", "قیمتش", "قیمتشون", "چنده", "موجود", "موجوده", "موجودی", "داره", "دارین", "دارید",
            "رنگ", "رنگش", "رنگی", "رنگبندی", "سایز", "سایزش", "مدل", "مدلش"}
_FILLER = {"چند", "چقدر", "چقدره", "هست", "هستش", "نیست", "اون", "این", "همون", "همین", "یکی", "چه",
           "چی", "رو", "را", "آیا", "لطفا", "سلام", "و", "هم", "دیگه", "تومن", "تومان", "است"}
CONTEXT_SECONDS = 30 * 60
_context = {}  # user_id -> (time, product ids); memory only, gone after a restart
_lock = threading.Lock()


def remember(uid, ids):
    with _lock:
        if len(_context) > 2000:
            _context.clear()
        if ids:
            _context[uid] = (time.time(), list(ids))


def recall(uid):
    stamp, ids = _context.get(uid, (0, []))
    return ids if time.time() - stamp < CONTEXT_SECONDS else []


def asks_detail(text):
    return any(w in _ASPECTS for w in text.split())


def mentioned(text, variants):
    """Colours, sizes and option names of these variants that the customer wrote."""
    values = {str(v[k]).strip() for v in variants for k in ("color", "size", "title") if v.get(k)}
    out = []
    for value in sorted(values):
        n = normalize(value)
        # a bare number is a budget or a quantity unless «سایز» is written
        if n and (has(text, f"سایز {n}") if n.isdigit() else has(text, n) or has(text, n + "ش")):
            out.append(value)
    return out


def is_follow_up(text, variants=()):
    """«قیمتش چنده؟» / «قرمزش هست؟»: nothing in it names another product."""
    known = set()
    for value in mentioned(text, variants):
        for w in normalize(value).split():
            known |= {w, w + "ش"}
    words = text.split()
    return (0 < len(words) <= 6 and (asks_detail(text) or bool(known))
            and all(w in _ASPECTS or w in _FILLER or w in known for w in words))


def order_number(text):
    """«سفارش ۱۲ کجاست» -> 12; «سفارش ۲ تا کیف» is a quantity, not a number."""
    m = re.search(r"(?:^| )(?:سفارش|فاکتور)(?: شماره)? (\d{1,9})(?! ?(?:تا|عدد|دونه|دانه)(?: |$)|[\d.])(?= |$)", text)
    return int(m.group(1)) if m else None


_CHEAPER = re.compile(r"(?:^| )(?:ارزان|ارزون) ?تر(?:ش)?(?= |$)")


def wants_cheaper(text):
    """«ارزون‌ترش رو ندارید؟» about the product just shown (not «ارزون‌ترین»)."""
    if not _CHEAPER.search(text):
        return False
    rest = _CHEAPER.sub(" ", text).split()
    return all(w in _ASPECTS or w in _FILLER or w in ("ندارید", "ندارین", "نداری", "ازش", "از") for w in rest)


# ------------------------------------------------------ unanswered questions
def question_key(question):
    """Short stable id for a button: the list may change before it is tapped."""
    return hashlib.sha1(question.encode("utf-8")).hexdigest()[:10]


def drop_missed(db, question):
    with _lock:
        rows = [x for x in load_missed(db) if x["q"] != question]
        db.set_setting("auto_missed", json.dumps(rows, ensure_ascii=False))


def load_missed(db):
    try:
        return [x for x in json.loads(db.setting("auto_missed") or "[]") if x.get("q")]
    except (ValueError, AttributeError, TypeError):
        return []


def log_missed(db, text):
    """Keep what the bot could not answer, so the admin can teach it."""
    text = re.sub(r"\d{5,}", "…", text)[:80]  # no phone or card numbers
    if not text or len(text.split()) > 15:
        return
    with _lock:
        rows = load_missed(db)
        old = next((x for x in rows if x["q"] == text), None)
        if old:
            rows.remove(old)
        rows.append({"q": text, "n": (old["n"] if old else 0) + 1})
        db.set_setting("auto_missed", json.dumps(rows[-25:], ensure_ascii=False))


def load_faq(db):
    try:
        return [x for x in json.loads(db.setting("auto_faq") or "[]") if x.get("k") and x.get("a")]
    except (ValueError, AttributeError, TypeError):
        return []


def _same_word(a, b):
    if a == b:
        return True
    if a.lstrip("ن") == b.lstrip("ن"):  # «دارد» and «ندارد» ask opposite things
        return False
    return min(len(a), len(b)) >= 4 and bool(get_close_matches(a, [b], 1, 0.8))


def similarity(text, question):
    """How close a message is to a whole taught question, 0 to 1."""
    mine = [w for w in text.split() if w not in _STOP and w not in _FILLER]
    theirs = [w for w in understand(question).split() if w not in _STOP and w not in _FILLER]
    if len(theirs) < 2:
        return 0
    missing = [t for t in theirs if not any(_same_word(t, m) for m in mine)]
    extra = [m for m in mine if not any(_same_word(t, m) for t in theirs)]
    if missing and extra:  # «ارسال به تبریز» is not «ارسال به کرج»
        return 0
    score = 1 - (len(missing) + len(extra)) / max(len(mine), len(theirs))
    return score if score >= 0.75 else 0


def faq_answer(db, text):
    items = load_faq(db)
    for item in items:
        if any(understand(k) and (has(text, understand(k)) or has(text, k)) for k in item["k"]):
            return item["a"]
    best = max(((similarity(text, k), item["a"]) for item in items for k in item["k"]),
               key=lambda x: x[0], default=(0, None))
    return best[1] if best[0] else None


def find_products(db, text, limit=5):
    """Match by product or category title; tolerates plurals and small typos."""
    words = [stem(w) for w in text.split() if w not in _STOP]
    words = [w for w in words if len(w) >= 2]
    scored = []
    for row in db.all("SELECT p.id,p.title,c.title category FROM products p "
                      "LEFT JOIN categories c ON c.id=p.category_id "
                      f"WHERE {VISIBLE} ORDER BY p.id DESC"):
        title = [stem(w) for w in normalize(row["title"]).split()]
        category = [stem(w) for w in normalize(row["category"] or "").split()]
        score = 0
        for w in words:
            if w in title:
                score += 3
            elif w in category:
                score += 2
            elif len(w) >= 4 and get_close_matches(w, title, 1, 0.8):
                score += 1
        if score:
            scored.append((score, row["id"]))
    scored.sort(key=lambda x: -x[0])
    return [pid for _, pid in scored[:limit]]
