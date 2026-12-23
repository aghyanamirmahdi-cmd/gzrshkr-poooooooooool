# -*- coding: utf-8 -*-
"""Deterministic, dependency-free gift recommendations shared by bot and mini app."""

import hashlib
import json
import re
from pathlib import Path

from .autoreply import stem
from .service import VISIBLE, money

WEIGHTS = {
    "interest": 4,
    "recipient": 3,
    "occasion": 3,
    "age": 2,
    "featured": 1,
    "bestseller": 1,
}

RECIPIENTS = {
    "woman": "خانم",
    "man": "آقا",
    "girl": "دختربچه",
    "boy": "پسربچه",
    "any": "فرقی ندارد",
}
# انتخابِ کاربر: اول جنسیت، بعد رنج سنی؛ مخاطب (دختربچه/خانم…) از ترکیب این دو ساخته می‌شود
GENDERS = {"woman": "👩 دختر / خانم", "man": "👨 پسر / آقا", "any": "🤷 فرقی ندارد"}
AGE_CHOICES = {
    "child": "🧒 کودک (تا ۱۲)",
    "teen": "🎒 نوجوان (۱۳ تا ۱۷)",
    "18_30": "🎓 ۱۸ تا ۳۰ سال",
    "31_50": "💼 ۳۱ تا ۵۰ سال",
    "50_plus": "👓 بالای ۵۰ سال",
}


def recipient_for(gender, age):
    if gender in ("woman", "girl"):
        return "girl" if age in ("child", "teen") else "woman"
    if gender in ("man", "boy"):
        return "boy" if age in ("child", "teen") else "man"
    return "any"


AGES = {
    "child": "کودک",
    "teen": "نوجوان",
    "18_30": "۱۸ تا ۳۰ سال",
    "31_50": "۳۱ تا ۵۰ سال",
    "50_plus": "بالای ۵۰ سال",
}
OCCASIONS = {
    "birthday": "تولد",
    "anniversary": "سالگرد",
    "mother_father_day": "روز مادر یا پدر",
    "yalda": "یلدا",
    "nowruz": "نوروز",
    "thanks": "تشکر",
    "valentine": "ولنتاین",
    "graduation": "فارغ‌التحصیلی",
    "teacher": "روز معلم و استاد",
    "new_home": "خانه‌ی نو",
    "newborn": "تولد نوزاد",
    "none": "بدون مناسبت",
}
INTERESTS = {
    "beauty": "زیبایی",
    "fashion": "مد",
    "home": "خانه",
    "technology": "فناوری",
    "sport": "ورزش",
    "book_art": "کتاب و هنر",
    "food": "خوراکی",
    "game": "بازی",
    "travel": "سفر و طبیعت",
    "car": "خودرو",
    "pet": "حیوان خانگی",
    "plant": "گل و گیاه",
}

# Built-in words live in gift_keywords.json; a shop adds or disables words in the gift_keywords table.
_BASE_KEYWORDS = json.loads(Path(__file__).with_name("gift_keywords.json").read_text(encoding="utf-8"))
OPTIONS = {"recipient": RECIPIENTS, "age": AGES, "occasion": OCCASIONS, "interest": INTERESTS}
NONE = "__none__"  # the admin decided this dimension has no tag (detection stays off)
_ADULT, _CHILD = {"woman", "man"}, {"girl", "boy"}

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize(value):
    value = str(value or "").translate(_DIGITS).replace("ي", "ی").replace("ك", "ک")
    value = value.replace("\u200c", " ").lower()
    value = re.sub(r"[^\w\s]", " ", value)
    return " ".join(value.split())


def _stemmed(text):
    return " ".join(stem(word) for word in text.split())


def library(db=None):
    """{kind: {value: {normalized phrase: phrase as written}}} for this shop."""
    result = {kind: {value: {} for value in options} for kind, options in OPTIONS.items()}
    for kind, values in _BASE_KEYWORDS.items():
        for value, phrases in values.items():
            if value in result.get(kind, {}):
                result[kind][value].update({normalize(p): p for p in phrases if normalize(p)})
    for row in (db.all("SELECT kind,value,phrase,disabled FROM gift_keywords") if db else []):
        words = result.get(row["kind"], {}).get(row["value"])
        if words is None:
            continue
        if row["disabled"]:
            words.pop(normalize(row["phrase"]), None)
        else:
            words[normalize(row["phrase"])] = row["phrase"]
    return result


def _check_target(kind, value):
    if value not in OPTIONS.get(kind, {}):
        raise ValueError("دسته‌ی کلیدواژه نامعتبر است")


def add_keyword(db, kind, value, phrase):
    """Add a word (or bring back a disabled one). Returns the stored form."""
    _check_target(kind, value)
    key = normalize(phrase)
    if not 2 <= len(key) <= 40:
        raise ValueError("هر کلیدواژه باید بین ۲ تا ۴۰ نویسه باشد")
    db.execute("DELETE FROM gift_keywords WHERE kind=? AND value=? AND phrase=?", (kind, value, key))
    if key not in library()[kind][value]:
        db.execute("INSERT INTO gift_keywords(kind,value,phrase,disabled) VALUES(?,?,?,0)", (kind, value, key))
    return key


def keyword_id(phrase):
    """Short stable id: Persian phrases do not fit in Telegram callback data."""
    return hashlib.sha1(normalize(phrase).encode("utf-8")).hexdigest()[:10]


def remove_keyword(db, kind, value, word_id):
    _check_target(kind, value)
    key = next((k for k in library(db)[kind][value] if keyword_id(k) == word_id), None)
    if key is None:
        return None
    db.execute("DELETE FROM gift_keywords WHERE kind=? AND value=? AND phrase=?", (kind, value, key))
    if key in library()[kind][value]:  # built-in words are disabled, not deleted
        db.execute("INSERT INTO gift_keywords(kind,value,phrase,disabled) VALUES(?,?,?,1)", (kind, value, key))
    return key


# ترکیب‌هایی که معنای جزءشان را عوض می‌کنند («قهوه‌ای» رنگ است، نه خوراکی)
_JOIN = {"قهوه ای": "قهوهای", "قهوه ساز": "قهوهساز", "قهوه جوش": "قهوهجوش", "چای ساز": "چایساز", "مادر برد": "مادربرد"}
# کلمه‌های دوپهلو: در عنوان و دسته معتبرند، ولی یک اشاره در توضیحات کافی نیست («با طراحی زیبا»)
_WEAK = {"طراحی", "هنر", "مد", "خانه", "منزل", "بازی", "پوست", "هوشمند", "عمومی", "جوان", "بافت", "کرم", "کابل"}
# کالاهایی که مخاطبشان معلوم است؛ فقط وقتی جنسیت صریح نوشته نشده
_IMPLIED = {"man": ("ریش تراش", "کراوات"), "woman": ("رژ لب", "ریمل", "مانتو", "روسری", "خط چشم", "اپیلاتور")}
_TOYS = ("اسباب بازی", "عروسک")


def _prepare(text):
    text = f" {normalize(text)} "
    text = re.sub(r" (?:ها|های|هایی)(?= )", "", text)       # «کتاب‌ها» → «کتاب»
    for phrase, joined in _JOIN.items():
        text = text.replace(f" {phrase} ", f" {joined} ")
    return text


def _negated(text, phrase):
    """«بدون شارژر»، «غیر ورزشی»، «مناسب کودک نیست»."""
    p = re.escape(phrase)
    hits = len(re.findall(f"(?<= ){p}(?= )", text))
    denied = len(re.findall(f"(?<= )(?:بدون|غیر|فاقد) {p}(?= )|(?<= ){p} (?:نیست|نمی باشد)(?= )", text))
    return hits > 0 and denied >= hits


def _age_bands(low, high=None):
    """بازه‌ی سنیِ نوشته‌شده → گروه‌های کادویاب. high=None یعنی «به بالا»."""
    if high is None:
        if low >= 50:
            return {"50_plus"}
        if low >= 13:
            return {"teen"} if low < 18 else set()
        return {"child", "teen"} if low >= 8 else {"child"}
    bands = (("child", 0, 12), ("teen", 13, 17), ("18_30", 18, 30), ("31_50", 31, 50), ("50_plus", 51, 120))
    return {name for name, a, b in bands if low <= b and high >= a} if low <= high else set()


def _ages_from_numbers(row):
    raw = str(_text_for(row)).translate(_DIGITS).replace("\u200c", " ")
    not_warranty = r"(?!\s*(?:گارانتی|ضمانت))"
    found = set()
    for m in re.finditer(r"(\d{1,2})\s*(?:تا|الی|-|–)\s*(\d{1,2})\s*(سال(?:ه|گی)?|ماه(?:ه|گی)?)" + not_warranty, raw):
        low, high = int(m.group(1)), int(m.group(2))
        if m.group(3).startswith("ماه"):                        # فقط سنِ نوزاد/کودک
            if re.search(r"نوزاد|کودک|بچه|سیسمونی|اسباب", raw):
                found |= {"child"}
        else:
            found |= _age_bands(low, high)
    for m in re.finditer(r"(\d{1,2})\s*سال\s*به\s*بالا|(?:سن|سنین|مناسب)\s*(?:بالای|از)\s*(\d{1,2})\s*سال" + not_warranty, raw):
        found |= _age_bands(int(m.group(1) or m.group(2)))
    for m in re.finditer(r"(?:دختر|پسر|کودک|بچه)(?:\s*بچه)?\s*(\d{1,2})\s*ساله", raw):
        found |= _age_bands(int(m.group(1)), int(m.group(1)))
    return found


def detect_evidence(row, words=None):
    """{kind: {value: کلمه‌ای که باعث تشخیص شد}} از عنوان، توضیحات و دسته‌ی محصول."""
    words = words or library()
    strong = [_prepare(row.get("title")), _prepare(row.get("category"))]
    weak = _prepare(row.get("description"))
    stemmed = {t: f" {_stemmed(t.strip())} " for t in strong + [weak]}

    def found(phrase):
        key = _prepare(phrase).strip()
        if not key:
            return False
        forms = {key, key.replace(" ", "")}                     # «دختر بچه» و «دختربچه»
        for text in strong + ([] if key in _WEAK else [weak]):
            if any(_negated(text, f) for f in forms):
                continue
            if any(f" {f} " in text for f in forms) or f" {_stemmed(key)} " in stemmed[text]:
                return True
        return False

    result = {kind: {} for kind in words}
    for kind, values in words.items():
        for value, phrases in values.items():
            for norm, written in phrases.items():
                if found(norm):
                    result[kind][value] = written
                    break

    # --- نتیجه‌گیری‌ها
    for band in _ages_from_numbers(row):
        result["age"].setdefault(band, "سن نوشته‌شده")
    if not result["age"]:
        toy = next((t for t in _TOYS if found(t)), None)
        if toy:
            result["age"]["child"] = toy
    who = result["recipient"]
    if not who:
        ages = set(result["age"])
        for word, child, adult in (("دخترانه", "girl", "woman"), ("پسرانه", "boy", "man")):
            if found(word):
                if not ages or ages & {"child", "teen"}:
                    who[child] = word
                if not ages or ages - {"child", "teen"}:
                    who[adult] = word
        for match in re.finditer(r" (دختر|پسر) (?:\d{1,2}) ساله ", " ".join(strong + [weak])):
            if ages & {"child", "teen"}:
                who["girl" if match.group(1) == "دختر" else "boy"] = match.group(1)
    if not who:
        for value, terms in _IMPLIED.items():
            term = next((t for t in terms if found(t)), None)
            if term:
                who[value] = term
    return result


def detect_tags(row, words=None):
    """Read tags from a product's title, description and category."""
    return {kind: set(values) for kind, values in detect_evidence(row, words).items()}


def _effective(manual, detected):
    """Manual tags win per dimension; detection fills the dimensions the admin did not touch."""
    return {kind: (manual[kind] - {NONE} if manual.get(kind) else detected.get(kind, set()))
            for kind in OPTIONS}


def product_tags(db, product_id):
    """(manual, effective) tags of one product, or None when it does not exist."""
    row = db.one("SELECT p.*,c.title AS category FROM products p "
                 "LEFT JOIN categories c ON c.id=p.category_id WHERE p.id=?", (product_id,))
    if not row:
        return None
    manual = _tags_by_product(db).get(int(product_id), {})
    return manual, _effective(manual, detect_tags(dict(row), library(db)))


def toggle_tag(db, product_id, kind, value):
    _check_target(kind, value)
    current = set(product_tags(db, product_id)[1][kind])
    current ^= {value}
    row = db.one("SELECT p.*,c.title AS category FROM products p "
                 "LEFT JOIN categories c ON c.id=p.category_id WHERE p.id=?", (product_id,))
    # Same as what detection says: keep this dimension automatic.
    stored = [] if current == detect_tags(dict(row), library(db))[kind] else sorted(current or {NONE})
    with db.transaction() as con:
        con.execute("DELETE FROM product_gift_tags WHERE product_id=? AND kind=?", (product_id, kind))
        con.executemany("INSERT INTO product_gift_tags(product_id,kind,value) VALUES(?,?,?)",
                        [(product_id, kind, v) for v in stored])


def reset_tags(db, product_id):
    db.execute("DELETE FROM product_gift_tags WHERE product_id=?", (product_id,))


def undetected_products(db):
    """Products with no manual tag where detection finds nothing either (newest first)."""
    words, tagged = library(db), _tags_by_product(db)
    rows = db.all("SELECT p.*,c.title AS category FROM products p "
                  "LEFT JOIN categories c ON c.id=p.category_id ORDER BY p.id DESC")
    return [dict(r) for r in rows
            if r["id"] not in tagged and not any(detect_tags(dict(r), words).values())]


def _tags_by_product(db):
    try:
        rows = db.all("SELECT product_id,kind,value FROM product_gift_tags ORDER BY product_id,kind,value")
    except Exception:
        # Allows the module to be imported against an older/uninitialized DB.
        return {}
    result = {}
    for row in rows:
        result.setdefault(int(row["product_id"]), {}).setdefault(str(row["kind"]), set()).add(str(row["value"]))
    return result


def _text_for(row):
    return " ".join(str(row.get(k) or "") for k in ("title", "description", "category"))


def _classify_audience(manual, tags):
    # Manual tags are consulted first so detection never overrides the admin.
    for source in (manual, tags):
        recipients = source.get("recipient", set())
        if bool(recipients & _CHILD) != bool(recipients & _ADULT):
            return "child" if recipients & _CHILD else "adult"
        ages = source.get("age", set()) - {NONE}
        if ages and ages <= {"child", "teen"}:
            return "child"
        if ages and ages <= {"18_30", "31_50", "50_plus"}:
            return "adult"
    return "unknown"


def _age_compatible(manual, tags, age):
    group = "child" if age in ("child", "teen") else "adult"
    return _classify_audience(manual, tags) in ("unknown", group)


def _recipient_compatible(tags, recipient):
    """Hard filter: skip products clearly meant for somebody else. No information passes."""
    meant_for = tags["recipient"]
    return recipient == "any" or not meant_for or bool(meant_for & {recipient, "any"})


def _age_fits(tags, age):
    """A product without any age information is not treated as a mismatch."""
    return not tags["age"] or age in tags["age"]


def _candidate_rows(db, budget_max):
    rows = db.all(
        "SELECT p.*,c.title AS category "
        f"FROM products p LEFT JOIN categories c ON c.id=p.category_id WHERE {VISIBLE} ORDER BY p.id DESC"
    )
    candidates = []
    for raw in rows:
        row = dict(raw)
        has_variants = bool(db.one("SELECT 1 FROM variants WHERE product_id=? LIMIT 1", (row["id"],)))
        if has_variants:
            variants = db.all("SELECT price_delta,stock FROM variants WHERE product_id=? AND active=1 AND stock>0 ORDER BY id",
                              (row["id"],))
            prices = [int(row["price"]) + int(v["price_delta"] or 0) for v in variants]
        else:
            prices = [int(row["price"])] if int(row.get("stock") or 0) > 0 else []
        prices = [p for p in prices if p >= 0]
        if budget_max is not None:
            prices = [p for p in prices if p <= budget_max]
        if not prices:
            continue
        row["display_price"] = min(prices)
        row["price_varies"] = len(set(prices)) > 1
        row["has_variants"] = has_variants
        candidates.append(row)
    return candidates


def _make_result(row, tags, answers, best_seller_ids):
    score = 0
    reasons = []
    recipient = answers["recipient"]
    age = answers["age"]
    occasion = answers["occasion"]
    interests = answers["interests"]

    if recipient != "any" and recipient in tags["recipient"]:
        score += WEIGHTS["recipient"]
        reasons.append(f"مناسب برای {RECIPIENTS[recipient]}")
    if age and age in tags["age"]:
        score += WEIGHTS["age"]
        reasons.append(f"متناسب با گروه سنی {AGES[age]}")
    if occasion != "none" and occasion in tags["occasion"]:
        score += WEIGHTS["occasion"]
        reasons.append(f"مناسب {OCCASIONS[occasion]}")
    matched = [x for x in interests if x in tags["interest"]]
    if matched:
        score += WEIGHTS["interest"] * len(matched)
        reasons.append("هم‌راستا با علاقه‌ی " + " و ".join(INTERESTS[x] for x in matched))
    if int(row.get("featured") or 0):
        score += WEIGHTS["featured"]
        reasons.append("پیشنهاد ویژه‌ی فروشگاه")
    if int(row["id"]) in best_seller_ids:
        score += WEIGHTS["bestseller"]
        reasons.append("از محصولات پرفروش")
    if answers["budget_max"] is not None:
        reasons.append("در بودجه‌ی شما")
    if not reasons:
        reasons.append("گزینه‌ای موجود از فروشگاه")
    return {"product_id": int(row["id"]), "score": score, "reasons": reasons,
            "category_id": row.get("category_id"), "display_price": int(row["display_price"])}


def _quality(row, tags, manual, answers, words, rating):
    """ترتیب بین محصولات هم‌امتیاز: ربطِ روشن‌تر، نظر خریداران، نزدیکی به بودجه."""
    title = {"title": row.get("title"), "description": "", "category": row.get("category")}
    in_title = detect_tags(title, words)
    wanted = {"recipient": {answers["recipient"]}, "age": {answers["age"]},
              "occasion": {answers["occasion"]}, "interest": set(answers["interests"])}
    value = 0.0
    for kind, chosen in wanted.items():
        value += 2 * len(chosen & tags[kind] & in_title[kind])          # در خودِ عنوان آمده
        value += len(chosen & tags[kind] & manual.get(kind, set()))     # تأییدشده‌ی مدیر
    if rating:
        value += rating - 3                                             # امتیاز بد پایین می‌رود
    if answers["budget_max"]:
        value += 2 * min(1.0, row["display_price"] / answers["budget_max"])
    return value


def _diversify(items, limit=None):
    ordered = []
    counts = {}
    remaining = list(items)
    while remaining:
        index = next((i for i, item in enumerate(remaining)
                      if counts.get(item.get("category_id"), 0) < 2), 0)
        item = remaining.pop(index)
        category = item.get("category_id")
        counts[category] = counts.get(category, 0) + 1
        ordered.append(item)
        if limit is not None and len(ordered) >= limit:
            break
    return ordered


def recommend(db, recipient, age, occasion, interests=None, budget_max=None, limit=5, offset=0):
    """Return deterministic ranked suggestions and which soft conditions were relaxed."""
    if not isinstance(recipient, str) or recipient not in RECIPIENTS or not isinstance(age, str) or age not in AGES or not isinstance(occasion, str) or occasion not in OCCASIONS:
        raise ValueError("ورودی کادویاب نامعتبر است")
    if recipient in ("girl", "boy") and age not in ("child", "teen"):
        raise ValueError("برای دختربچه و پسربچه فقط سن کودک یا نوجوان مجاز است")
    if recipient in ("woman", "man") and age not in ("18_30", "31_50", "50_plus"):
        raise ValueError("برای خانم و آقا گروه سنی بزرگسال انتخاب کن")
    interests = list(dict.fromkeys(interests or []))
    if len(interests) > 3 or any(x not in INTERESTS for x in interests):
        raise ValueError("علاقه‌ها نامعتبر هستند")
    if budget_max is not None and (isinstance(budget_max, bool) or not isinstance(budget_max, int) or budget_max < 0 or budget_max > 10**9):
        raise ValueError("بودجه نامعتبر است")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
        raise ValueError("تعداد نتیجه نامعتبر است")
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 100:
        raise ValueError("صفحه نامعتبر است")

    answers = {"recipient": recipient, "age": age, "occasion": occasion,
               "interests": interests, "budget_max": budget_max}
    manual_tags = _tags_by_product(db)
    words = library(db)
    candidates = _candidate_rows(db, budget_max)
    tags_map = {row["id"]: _effective(manual_tags.get(row["id"], {}), detect_tags(row, words))
                for row in candidates}
    best_seller_ids = {int(r["id"]) for r in db.all(
        "SELECT oi.product_id id FROM order_items oi JOIN orders o ON o.id=oi.order_id "
        "WHERE o.status IN ('confirmed','processing','shipped','delivered') "
        "GROUP BY oi.product_id ORDER BY SUM(oi.quantity) DESC,oi.product_id DESC LIMIT 20")}

    ratings = {int(r["product_id"]): float(r["a"]) for r in db.all(
        "SELECT product_id,AVG(rating) a FROM reviews GROUP BY product_id")}

    # Only relax conditions the customer actually selected; avoid telling a
    # customer that an empty interest/occasion choice was removed.
    relax_order = []
    if interests:
        relax_order.append("interest")
    if occasion != "none":
        relax_order.append("occasion")
    relax_order.append("age")
    stages = [[]]
    for condition in relax_order:
        stages.append(stages[-1] + [condition])
    dropped = []
    selected = []
    for stage in stages:
        dropped = list(stage)
        selected = []
        for row in candidates:
            tags = tags_map[row["id"]]
            if (not _age_compatible(manual_tags.get(row["id"], {}), tags, age)
                    or not _recipient_compatible(tags, recipient)):
                continue
            if "interest" not in dropped and interests and not not tags["interest"].isdisjoint(interests):
                continue
            if "occasion" not in dropped and occasion != "none" and not occasion in tags["occasion"]:
                continue
            if "age" not in dropped and not _age_fits(tags, age):
                continue
            item = _make_result(row, tags, answers, best_seller_ids)
            rating = ratings.get(int(row["id"]))
            if rating and rating >= 4:
                item["reasons"].append(f"امتیاز خریداران {rating:.1f} از ۵")
            item["quality"] = _quality(row, tags, manual_tags.get(row["id"], {}), answers, words, rating)
            selected.append(item)
        if selected:
            break

    if not selected:
        dropped = []  # nothing was found, so there is no relaxation to announce
    selected.sort(key=lambda x: (-x["score"], -x["quality"], -x["product_id"]))
    ranked = _diversify(selected)
    page = ranked[offset:offset + limit]
    return {
        "items": [{k: v for k, v in item.items() if k not in ("category_id", "quality")} for item in page],
        "relaxed": dropped,
        "has_more": offset + limit < len(ranked),
        "total": len(ranked),
    }


def budget_options(db):
    """Build useful upper-budget choices from prices that are actually purchasable."""
    rows = db.all(f"SELECT p.id,p.price,p.stock FROM products p WHERE {VISIBLE}")
    prices = []
    for row in rows:
        has_variants = bool(db.one("SELECT 1 FROM variants WHERE product_id=? LIMIT 1", (row["id"],)))
        if has_variants:
            vals = db.all("SELECT price_delta FROM variants WHERE product_id=? AND active=1 AND stock>0", (row["id"],))
            prices.extend(int(row["price"]) + int(v["price_delta"] or 0) for v in vals)
        elif int(row["stock"] or 0) > 0:
            prices.append(int(row["price"]))
    prices = sorted(set(p for p in prices if 0 <= p <= 10**9))
    if not prices:
        return []
    # Distinct quantiles avoid offering duplicate caps in small catalogues.
    caps = []
    for q in (0.25, 0.5, 0.75, 1.0):
        cap = prices[min(len(prices) - 1, max(0, int((len(prices) - 1) * q)))]
        if cap not in caps:
            caps.append(cap)
    return [{"value": cap, "label": f"تا {money(cap)} تومان"} for cap in caps]


def parse_budget_text(text):
    """Parse plain amounts such as 500000, «۵۰۰ هزار» and «۱.۵ میلیون»."""
    # Reuse the store's existing «تا/زیر/حداکثر» parser first, then accept a bare amount.
    try:
        from . import autoreply
        existing = autoreply.price_limit(autoreply.normalize(text))
        if existing is not None:
            return existing if 0 <= existing <= 10**9 else None
    except Exception:
        pass
    raw = str(text or "").translate(_DIGITS).replace("٬", "").replace(",", "").replace("،", "")
    raw = raw.strip().lower().replace("تومان", "").replace("تومن", "").replace(" ", "")
    multiplier = 1
    if "میلیون" in raw:
        raw = raw.replace("میلیون", "")
        multiplier = 1_000_000
    elif "هزار" in raw:
        raw = raw.replace("هزار", "")
        multiplier = 1_000
    raw = raw.replace("٫", ".").replace("/", ".")
    if not re.fullmatch(r"\d+(?:\.\d+)?", raw):
        return None
    try:
        value = int(round(float(raw) * multiplier))
    except (ValueError, OverflowError):
        return None
    return value if 0 <= value <= 10**9 else None


# ------------------------------------------------------------------ درخواست با یک جمله
# نسبت‌ها به ترتیبِ بررسی: عبارت‌های دوکلمه‌ای اول (پسوندها را _has_word می‌پذیرد)
_PEOPLE = (
    ("old_woman", ("مادربزرگ", "مادر بزرگ", "مامان بزرگ", "مامانبزرگ")),
    ("old_man", ("پدربزرگ", "پدر بزرگ", "بابا بزرگ", "بابابزرگ")),
    ("woman", ("دوست دختر", "مامان", "مادر", "خانم", "خانوم", "زن", "همسرم", "خواهر", "خاله", "عمه", "نامزدم")),
    ("man", ("دوست پسر", "بابا", "پدر", "آقا", "اقا", "مرد", "شوهر", "برادر", "داداش", "دایی", "عمو")),
    ("girl", ("دختر", "دخترک", "دختربچه")),
    ("boy", ("پسر", "پسرک", "پسربچه")),
)
# برای مناسبت فقط عبارت صریح؛ «برای مادرم» یعنی مخاطب، نه روز مادر
_ROLE_WORDS = {"مادر", "پدر", "معلم", "استاد"}


def _has_word(text, phrase):
    """با پسوندهای محاوره: مامانم، بابام، دخترمون، کتابه."""
    return bool(re.search(rf"(?<= ){re.escape(phrase)}(?:م|ام|مون|ت|ش|ه|و)?(?= )", text))


def _budget_from(text):
    unit = r"(?:\s*(هزار|میلیون))?(?:\s*(?:تومان|تومن))?"
    number = r"(\d+(?:\.\d+)?)"
    m = (re.search(rf"(?:تا|زیر|حداکثر|بودجه(?:م|ام)?)\s*{number}{unit}(?!\s*سال)", text)
         or re.search(rf"{number}\s*(هزار|میلیون)", text)
         or re.search(rf"{number}(?=\s*(?:تومان|تومن))()", text))
    if not m:
        return None
    value = float(m.group(1)) * {"هزار": 1000, "میلیون": 1_000_000}.get(m.group(2), 1)
    # «تا ۵۰۰» بدون واحد مبهم است
    return int(value) if 1000 <= value <= 10**9 else None


def parse_request(text, words=None):
    """«برای مامانم ۵۰ ساله، تولد، عاشق کتاب، تا ۵۰۰ هزار» → فقط چیزهایی که فهمیده شد."""
    words = words or library()
    raw = str(text or "").translate(_DIGITS).replace("٫", ".").replace("\u200c", " ")
    clean = _prepare(raw)
    found = {}

    who = next((group for group, names in _PEOPLE if any(_has_word(clean, n) for n in names)), None)

    age = None
    m = re.search(r"(\d{1,2})\s*(?:ساله|سالشه|سالش|سالمه|سال)(?!\w)", raw)
    if m:
        n = int(m.group(1))
        age = "child" if n <= 12 else "teen" if n <= 17 else "18_30" if n <= 30 else "31_50" if n <= 50 else "50_plus"
    else:
        age = next((key for key, word in (("child", "کودک"), ("child", "بچه"), ("teen", "نوجوان"))
                    if _has_word(clean, word)), None)

    if who:
        if who.startswith("old_"):
            who, age = who[4:], age or "50_plus"
        if who in ("girl", "boy") and age not in (None, "child", "teen"):
            who = "woman" if who == "girl" else "man"
        if who in ("woman", "man") and age in ("child", "teen"):
            who = "girl" if who == "woman" else "boy"
        if who in ("girl", "boy"):
            age = age or "child"
        found["recipient"] = who
    if age:
        found["age"] = age

    for value, phrases in words["occasion"].items():
        if any(_has_word(clean, key) for key in (_prepare(p).strip() for p in phrases)
               if key and key not in _ROLE_WORDS):
            found["occasion"] = value
            break

    interests = [value for value, phrases in words["interest"].items()
                 if any(_has_word(clean, key) and not _negated(clean, key)
                        for key in (_prepare(p).strip() for p in phrases) if key)]
    if interests:
        found["interests"] = interests[:3]

    budget = _budget_from(raw.replace(",", "").replace("٬", ""))
    if budget is not None:
        found["budget_max"] = budget
    return found
