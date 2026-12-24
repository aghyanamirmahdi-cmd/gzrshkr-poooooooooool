# -*- coding: utf-8 -*-
"""Business rules shared by the Telegram bot and the mother-server mini app."""

import re
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Asia/Tehran")


# A product is on sale only if it is active and its category (if any) is not hidden.
VISIBLE = ("(p.active=1 AND NOT EXISTS(SELECT 1 FROM categories hc "
           "WHERE hc.id=p.category_id AND hc.active=0))")


SELLABLE_VARIANT = ("v.active=1 AND (v.stock>0 OR NOT EXISTS(SELECT 1 FROM varian"
                    "ts s WHERE s.product_id=p.id AND s.active=1 AND s.stock>0))")


def _price_in_range(tests):
    """True when something actually sold (a variant, or the product itself) is in range."""
    cond = " AND ".join(f"{{price}}{op}?" for op, _ in tests)
    return ("(CASE WHEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id) "
            "THEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id AND " + SELLABLE_VARIANT + " AND "
            + cond.format(price="p.price+v.price_delta") + ") ELSE " + cond.format(price="p.price") + " END)")


LOWEST_PRICE = ("COALESCE((SELECT MIN(p.price+v.price_delta) FROM variants v "
                f"WHERE v.product_id=p.id AND {SELLABLE_VARIANT}), p.price)")


WHEEL_PERIOD = 7 * 24 * 3600
MAX_UNPAID_ORDERS = 3
_COUPON_FAILS = {}


from . import post


class ShopError(Exception):
    def __init__(self, message, status=400, code="bad_request"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _now():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


def money(value):
    try:
        return f"{int(value):,}".translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    except Exception:
        return "۰"


def _code(value):
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return str(value or "").translate(digits).strip().upper()[:40]


def _as_int(v, name, minimum=0, maximum=10**9):
    if isinstance(v, bool):
        raise ShopError(f"مقدار {name} نامعتبر است")
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ShopError(f"مقدار {name} نامعتبر است")
    if n < minimum or n > maximum:
        raise ShopError(f"مقدار {name} خارج از محدوده است")
    return n


# Arabic and Persian keyboards type different code points for the same letter.
_FOLD = (("ي", "ی"), ("ك", "ک"), ("\u200c", " "))


def _fold(text):
    for old, new in _FOLD:
        text = text.replace(old, new)
    return text


def _fold_sql(column):
    for old, new in _FOLD:
        column = f"replace({column},'{old}','{new}')"
    return column


class ShopService:
    def __init__(self, db):
        self.db = db

    # --------------------------------------------------------------- catalogue
    def meta(self):
        settings = {k: self.db.setting(k) for k in (
            "shop_name", "welcome_text", "about_text", "support_text", "brand_color", "currency",
            )}
        categories = self.db.all("SELECT id,title FROM categories WHERE active=1 ORDER BY sort_order,id")
        featured = self.db.all(
            "SELECT p.*, (SELECT id FROM product_images i WHERE i.product_id=p.id ORDER BY sort_order,id LIMIT 1) image_id "
            f"FROM products p WHERE {VISIBLE} AND p.featured=1 ORDER BY p.id DESC LIMIT 8")
        return {"settings": settings, "categories": [dict(r) for r in categories],
                "featured": [self._product_row(r) for r in featured]}

    def _product_row(self, row):
        d = dict(row)
        d["price"] = int(d.get("price") or 0)
        d["compare_price"] = int(d.get("compare_price") or 0)
        base_stock = int(d.get("stock") or 0)
        variants = self.db.one(
            "SELECT COUNT(*) c, COALESCE(SUM(CASE WHEN active=1 THEN stock ELSE 0 END),0) s "
            "FROM variants WHERE product_id=?", (d["id"],))
        # Once a product has variants, the base stock is never sellable directly.
        # This also keeps an all-disabled-variants product unavailable.
        d["stock"] = int(variants["s"] if variants["c"] else base_stock)
        span = self.db.one(f"SELECT MIN(p.price+v.price_delta) low, MAX(p.price+v.price_delta) high "
                           f"FROM variants v JOIN products p ON p.id=v.product_id "
                           f"WHERE p.id=? AND {SELLABLE_VARIANT}", (d["id"],))
        # «price» stays the base price (variants add their delta to it); this is what to show
        d["display_price"] = d["price"] if span["low"] is None else int(span["low"])
        d["price_varies"] = span["low"] is not None and span["low"] != span["high"]
        d["image_id"] = int(d["image_id"]) if d.get("image_id") else None
        d["image_url"] = ""
        return d

    def list_products(self, category_id=None, q="", page=1, limit=12, sort="new", in_stock=False, on_sale=False, min_price=None, max_price=None):
        page = _as_int(page, "page", 1, 100000)
        limit = _as_int(limit, "limit", 1, 30)
        where = [VISIBLE]
        args = []
        if category_id is not None:
            where.append("p.category_id=?")
            args.append(_as_int(category_id, "category_id", 1))
        q = str(q or "").strip()[:80]
        if q:
            q = _fold(q)
            where.append(f"({_fold_sql('p.title')} LIKE ? OR {_fold_sql('p.description')} LIKE ?)")
            args.extend([f"%{q}%", f"%{q}%"])
        order = (f"{LOWEST_PRICE} ASC,p.id DESC" if sort == "price_asc"
                 else f"{LOWEST_PRICE} DESC,p.id DESC" if sort == "price_desc" else "p.id DESC")
        if in_stock:
            # Same rule as _product_row: once variants exist, only active variant stock counts.
            where.append(
                "(CASE WHEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id) "
                "THEN EXISTS(SELECT 1 FROM variants v WHERE v.product_id=p.id AND v.active=1 AND v.stock>0) "
                "ELSE p.stock>0 END)")
        if sort == "best":
            order = ("(SELECT COALESCE(SUM(oi.quantity),0) FROM order_items oi JOIN orders o ON o.id=oi.order_id "
                     "WHERE oi.product_id=p.id AND o.status IN ('confirmed','processing','shipped','delivered')) DESC,p.id DESC")
        if on_sale:
            where.append("p.compare_price>p.price")
        if sort == "discount":
            order = ("CASE WHEN p.compare_price>p.price THEN (p.compare_price-p.price)*1.0/p.compare_price "
                     "ELSE 0 END DESC,p.id DESC")
        if sort == "popular":
            order = "(SELECT COUNT(*) FROM favorites f WHERE f.product_id=p.id) DESC,p.id DESC"
        tests = [(op, _as_int(value, name))
                 for value, op, name in ((min_price, ">=", "min_price"), (max_price, "<=", "max_price"))
                 if value not in (None, "")]
        if tests:
            where.append(_price_in_range(tests))
            args.extend([value for _, value in tests] * 2)
        cond = " AND ".join(where)
        total = self.db.one(f"SELECT COUNT(*) c FROM products p WHERE {cond}", args)["c"]
        rows = self.db.all(
            f"SELECT p.*, (SELECT id FROM product_images i WHERE i.product_id=p.id ORDER BY sort_order,id LIMIT 1) image_id "
            f"FROM products p WHERE {cond} ORDER BY {order} LIMIT ? OFFSET ?",
            (*args, limit, (page - 1) * limit))
        return {"items": [self._product_row(r) for r in rows], "page": page, "limit": limit,
                "total": total, "pages": (total + limit - 1) // limit}

    def product(self, product_id):
        pid = _as_int(product_id, "product_id", 1)
        row = self.db.one(f"SELECT * FROM products p WHERE id=? AND {VISIBLE}", (pid,))
        if not row:
            raise ShopError("این محصول دیگر در دسترس نیست", 404, "not_found")
        d = self._product_row(row)
        d["images"] = [dict(x) for x in self.db.all(
            "SELECT id FROM product_images WHERE product_id=? ORDER BY sort_order,id", (pid,))]
        for im in d["images"]:
            im["url"] = ""
        d["variants"] = [dict(x) for x in self.db.all(
            "SELECT id,title,color,size,price_delta,stock FROM variants WHERE product_id=? AND active=1 ORDER BY id", (pid,))]
        return d

    def ensure_user(self, uid, username="", first_name=""):
        # Telegram user IDs are 64-bit safe identifiers and may exceed 1e9.
        uid = _as_int(uid, "user_id", 1, 10**16)
        self.db.execute(
            "INSERT INTO users(user_id,username,first_name,created_at,last_seen) VALUES(?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,first_name=excluded.first_name,last_seen=excluded.last_seen",
            (uid, str(username or "")[:64], str(first_name or "")[:128], _now(), _now()))
        self.db.execute("INSERT OR IGNORE INTO carts(user_id) VALUES(?)", (uid,))

    # -------------------------------------------------------------------- cart
    def _cart_id(self, uid):
        self.ensure_user(uid)
        row = self.db.one("SELECT id FROM carts WHERE user_id=?", (uid,))
        return row["id"]

    def cart(self, uid):
        cid = self._cart_id(uid)
        rows = self.db.all(
            f"SELECT ci.id,ci.product_id,ci.variant_id,ci.quantity,p.title,p.price,p.stock,{VISIBLE} active,"
            "v.active variant_active,"
            "EXISTS(SELECT 1 FROM variants vx WHERE vx.product_id=p.id) has_variants,"
            "v.title variant_title,v.price_delta,v.stock variant_stock,v.color variant_color,v.size variant_size,"
            "(SELECT id FROM product_images i WHERE i.product_id=p.id ORDER BY sort_order,id LIMIT 1) image_id "
            "FROM cart_items ci JOIN products p ON p.id=ci.product_id "
            "LEFT JOIN variants v ON v.id=ci.variant_id WHERE ci.cart_id=? ORDER BY ci.id", (cid,))
        items, subtotal = [], 0
        for r in rows:
            unit = int(r["price"]) + int(r["price_delta"] or 0)
            line = unit * int(r["quantity"])
            subtotal += line
            if unit < 0:
                raise ShopError("قیمت نهایی یکی از تنوع‌ها نامعتبر است", 409, "invalid_price")
            variant_title = r["variant_title"] or ""
            variant_meta = " · ".join(x for x in (r["variant_color"] or "", r["variant_size"] or "") if x)
            if variant_meta:
                variant_title = f"{variant_title} ({variant_meta})" if variant_title else variant_meta
            stock = int((r["variant_stock"] if r["variant_id"] else r["stock"]) or 0)
            problem = ""
            if (not r["active"] or (r["variant_id"] and not r["variant_active"])
                    or (not r["variant_id"] and r["has_variants"])):
                problem = "دیگر قابل فروش نیست؛ از سبد حذفش کن"
            elif stock <= 0:
                problem = "ناموجود شده؛ از سبد حذفش کن"
            elif stock < int(r["quantity"]):
                problem = f"فقط {money(stock)} عدد موجود است"
            items.append({"problem": problem, "id": r["id"], "product_id": r["product_id"], "variant_id": r["variant_id"],
                          "title": r["title"], "variant_title": variant_title, "quantity": r["quantity"],
                          "unit_price": unit, "line_total": line,
                          "image_url": f"/shop/media/{r['image_id']}" if r["image_id"] else ""})
        return {"items": items, "subtotal": subtotal, "count": sum(i["quantity"] for i in items)}

    def add_to_cart(self, uid, product_id, quantity=1, variant_id=None):
        pid = _as_int(product_id, "product_id", 1)
        qty = _as_int(quantity, "quantity", 1, 99)
        with self.db.transaction() as con:
            p = con.execute(f"SELECT * FROM products p WHERE id=? AND {VISIBLE}", (pid,)).fetchone()
            if not p:
                raise ShopError("محصول پیدا نشد", 404, "not_found")
            variant = None
            has_variants = con.execute("SELECT 1 FROM variants WHERE product_id=? LIMIT 1", (pid,)).fetchone()
            if variant_id is not None:
                variant_pk = _as_int(variant_id, "variant_id", 1)
                variant = con.execute("SELECT * FROM variants WHERE id=? AND product_id=? AND active=1", (variant_pk, pid)).fetchone()
                if not variant:
                    raise ShopError("تنوع انتخاب‌شده معتبر نیست")
            elif has_variants:
                raise ShopError("برای افزودن این محصول، ابتدا یک تنوع فعال انتخاب کن")
            stock = int(variant["stock"] if variant else p["stock"])
            unit_price = int(p["price"]) + int(variant["price_delta"] or 0) if variant else int(p["price"])
            if unit_price < 0:
                raise ShopError("قیمت نهایی این تنوع نامعتبر است", 409, "invalid_price")
            if stock < qty:
                raise ShopError("موجودی کافی نیست", 409, "out_of_stock")
            con.execute("INSERT OR IGNORE INTO users(user_id,created_at,last_seen) VALUES(?,?,?)", (uid, _now(), _now()))
            con.execute("INSERT OR IGNORE INTO carts(user_id) VALUES(?)", (uid,))
            cid = con.execute("SELECT id FROM carts WHERE user_id=?", (uid,)).fetchone()[0]
            row = con.execute("SELECT id,quantity FROM cart_items WHERE cart_id=? AND product_id=? AND variant_id IS ?",
                              (cid, pid, variant["id"] if variant else None)).fetchone()
            new_qty = qty + (int(row["quantity"]) if row else 0)
            if new_qty > min(stock, 99):
                raise ShopError("حداکثر تعداد هر قلم ۹۹ عدد و محدود به موجودی است", 409, "out_of_stock")
            if row:
                con.execute("UPDATE cart_items SET quantity=? WHERE id=?", (new_qty, row["id"]))
            else:
                con.execute("INSERT INTO cart_items(cart_id,product_id,variant_id,quantity) VALUES(?,?,?,?)",
                            (cid, pid, variant["id"] if variant else None, qty))
        return self.cart(uid)

    def set_cart_quantity(self, uid, item_id, quantity):
        iid = _as_int(item_id, "item_id", 1)
        qty = _as_int(quantity, "quantity", 0, 99)
        with self.db.transaction() as con:
            row = con.execute(
                "SELECT ci.*,p.stock,p.active,v.stock variant_stock,v.active variant_active, "
                "EXISTS(SELECT 1 FROM variants vx WHERE vx.product_id=p.id) has_variants FROM cart_items ci "
                "JOIN carts c ON c.id=ci.cart_id JOIN products p ON p.id=ci.product_id "
                "LEFT JOIN variants v ON v.id=ci.variant_id WHERE ci.id=? AND c.user_id=?",
                (iid, uid)).fetchone()
            if not row:
                raise ShopError("آیتم سبد پیدا نشد", 404, "not_found")
            if qty == 0:
                con.execute("DELETE FROM cart_items WHERE id=?", (iid,))
            else:
                stock = int(row["variant_stock"] if row["variant_id"] else row["stock"])
                if (not row["active"] or (row["variant_id"] and not row["variant_active"])
                        or (not row["variant_id"] and row["has_variants"]) or qty > stock):
                    raise ShopError("موجودی کافی نیست یا این تنوع دیگر فعال نیست", 409, "out_of_stock")
                con.execute("UPDATE cart_items SET quantity=? WHERE id=?", (qty, iid))
        return self.cart(uid)

    def remove_cart_item(self, uid, item_id):
        return self.set_cart_quantity(uid, item_id, 0)

    def shipping_methods(self):
        return [dict(r) for r in self.db.all("SELECT id,title,cost FROM shipping_methods WHERE active=1 ORDER BY sort_order,id")]

    def gift_wrap_price(self):
        """None when gift wrapping is off."""
        raw = str(self.db.setting("gift_wrap_price")).strip()
        return int(raw) if raw.isdigit() else None

    def free_shipping_min(self):
        raw = str(self.db.setting("free_shipping_min")).strip()
        return int(raw) if raw.isdigit() else 0

    def shipping_cost(self, cost, payable):
        """payable = goods after discount."""
        minimum = self.free_shipping_min()
        return 0 if minimum and payable >= minimum else int(cost)

    # --------------------------------------------- automatic offers
    def _percent(self, key):
        raw = str(self.db.setting(key)).strip()
        return min(90, int(raw)) if raw.isdigit() else 0

    def _wheel(self, uid):
        """(unused prize percent, last spin time); a prize lives for 7 days."""
        try:
            percent, ts = str(self.db.setting(f"wheel_{uid}")).split("|")
            percent, ts = int(percent), float(ts)
        except ValueError:
            return 0, 0.0
        return (percent if time.time() - ts < WHEEL_PERIOD else 0), ts

    def can_spin(self, uid):
        return bool(self._percent("wheel_max_percent")) and time.time() - self._wheel(uid)[1] >= WHEEL_PERIOD

    def spin_wheel(self, uid):
        with self.db.transaction() as con:  # locked: two taps give one prize
            if not self.can_spin(uid):
                raise ShopError("گردونه هر ۷ روز یک بار می‌چرخد", 409, "wheel_used")
            top = self._percent("wheel_max_percent")
            percent = 1 + min(secrets.randbelow(top), secrets.randbelow(top))
            self._save_wheel(con, uid, percent, time.time())
        return percent

    def _save_wheel(self, con, uid, percent, ts):
        con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (f"wheel_{uid}", f"{percent}|{ts}"))

    def best_offer(self, uid, subtotal):
        """The largest automatic discount. Offers never stack with each other or a coupon."""
        offers = [(0, "", "")]
        counts = self.db.one(
            "SELECT COALESCE(SUM(status!='cancelled'),0) live,"
            "COALESCE(SUM(status IN ('confirmed','processing','shipped','delivered')),0) paid "
            "FROM orders WHERE user_id=?", (uid,))
        if not counts["live"]:
            offers.append((self._percent("first_order_percent"), "تخفیف خرید اول", "first"))
        if counts["paid"] >= 3:
            offers.append((self._percent("loyalty_percent"), "تخفیف مشتری وفادار", "loyalty"))
        offers.append((self._wheel(uid)[0], "جایزه‌ی گردونه", "wheel"))
        percent, label, source = max(offers, key=lambda o: o[0])
        return {"discount": (subtotal * percent + 50) // 100, "label": label, "source": source}

    def check_coupon(self, uid, code, subtotal):
        """برای کدی که کاربر وارد می‌کند: بعد از ۱۰ کد اشتباه، ۱۰ دقیقه توقف."""
        key, now = (getattr(self.db, "path", ""), int(uid)), time.time()
        fails = [t for t in _COUPON_FAILS.get(key, []) if now - t < 600]
        if len(fails) >= 10:
            raise ShopError("کدهای اشتباه زیادی وارد شده؛ ده دقیقه‌ی دیگر امتحان کن", 429, "too_many_codes")
        try:
            return self.validate_coupon(code, subtotal)
        except ShopError as exc:
            if str(exc.message) == "کد تخفیف معتبر نیست":
                if len(_COUPON_FAILS) > 5000:
                    _COUPON_FAILS.clear()
                _COUPON_FAILS[key] = fails + [now]
            raise

    def validate_coupon(self, code, subtotal):
        code = _code(code)
        if not code:
            return {"code": "", "discount": 0}
        row = self.db.one("SELECT * FROM coupons WHERE code=? AND active=1", (code,))
        if not row:
            raise ShopError("کد تخفیف معتبر نیست")
        now = _now()
        if row["starts_at"] and now < row["starts_at"]:
            raise ShopError("زمان استفاده از این کد هنوز نرسیده است")
        if row["ends_at"] and now > row["ends_at"]:
            raise ShopError("اعتبار کد تخفیف تمام شده است")
        if row["max_uses"] and row["used_count"] >= row["max_uses"]:
            raise ShopError("ظرفیت استفاده از کد تخفیف تمام شده است")
        if subtotal < row["min_total"]:
            raise ShopError(f"حداقل مبلغ سبد برای این کد {money(row['min_total'])} تومان است")
        discount = (subtotal * int(row["amount"]) + 50) // 100 if row["kind"] == "percent" else int(row["amount"])
        return {"code": code, "discount": min(subtotal, max(0, discount))}

    # ----------------------------------------------------------- checkout/order
    def create_order(self, uid, payload):
        if self.db.setting("kyc_required") == "1":   # مالک پلتفرم احراز فروشنده را خواسته
            raise ShopError("فروش این فروشگاه موقتاً غیرفعال است", 503, "paused")
        if self.db.setting("maintenance") == "1":
            raise ShopError("فروشگاه فعلاً سفارش جدید نمی‌پذیرد", 503, "paused")
        if str(uid) in self.db.setting("blocked_ids").split(","):
            raise ShopError("امکان ثبت سفارش برای شما غیرفعال است", 403, "blocked")
        if not isinstance(payload, dict):
            raise ShopError("اطلاعات سفارش نامعتبر است")
        key = str(payload.get("idempotency_key") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", key):
            raise ShopError("شناسه‌ی ثبت سفارش نامعتبر است")
        name = str(payload.get("receiver_name") or "").strip()[:120]
        phone = re.sub(r"[^0-9+۰-۹٠-٩]", "", str(payload.get("phone") or ""))[:24]
        address = str(payload.get("address") or "").strip()[:1000]
        postal = re.sub(r"\D", "", str(payload.get("postal_code") or ""))[:20]
        note = str(payload.get("note") or "").strip()[:500]
        if len(name) < 2 or len(re.sub(r"\D", "", phone)) < 8 or len(address) < 8:
            raise ShopError("نام گیرنده، تلفن و نشانی کامل را وارد کن")
        shipping_id = _as_int(payload.get("shipping_id"), "shipping_id", 1)
        coupon_code = _code(payload.get("coupon_code"))
        gift_wrap = payload.get("gift_wrap") is True
        gift_message = str(payload.get("gift_message") or "").strip()[:300] if gift_wrap else ""
        if coupon_code:  # همان سقف حدس زدن، از مسیر ثبت سفارش هم
            try:
                self.check_coupon(uid, coupon_code, 10**12)
            except ShopError as exc:
                if exc.code == "too_many_codes" or exc.message == "کد تخفیف معتبر نیست":
                    raise
        with self.db.transaction() as con:
            existing = con.execute("SELECT id FROM orders WHERE user_id=? AND idempotency_key=?", (uid, key)).fetchone()
            if existing:
                return self.order(uid, existing["id"])
            # هر سفارش بدون پرداخت موجودی را رزرو می‌کند؛ بدون سقف، یک نفر می‌تواند انبار را خالی کند.
            unpaid = con.execute("SELECT COUNT(*) FROM orders WHERE user_id=? AND status='awaiting_payment'",
                                 (uid,)).fetchone()[0]
            if unpaid >= MAX_UNPAID_ORDERS:
                # an order with a receipt under review can be neither paid again nor cancelled
                open_orders = con.execute("SELECT COUNT(*) FROM orders WHERE user_id=? AND status='awaiting_payment' "
                                          "AND payment_status<>'pending_review'", (uid,)).fetchone()[0]
                raise ShopError("چند سفارش پرداخت‌نشده داری؛ اول یکی را پرداخت یا لغو کن" if open_orders else
                                "فیش‌هایت در انتظار بررسی است؛ بعد از بررسی می‌توانی سفارش جدید ثبت کنی",
                                409, "too_many_unpaid")
            cart = con.execute("SELECT id FROM carts WHERE user_id=?", (uid,)).fetchone()
            if not cart:
                raise ShopError("سبد خرید خالی است")
            items = con.execute(
                f"SELECT ci.product_id,ci.variant_id,ci.quantity,p.title,p.price,p.stock,{VISIBLE} active,"
                "v.title variant_title,v.price_delta,v.stock variant_stock,v.active variant_active, "
                "EXISTS(SELECT 1 FROM variants vx WHERE vx.product_id=p.id) has_variants "
                "FROM cart_items ci JOIN products p ON p.id=ci.product_id "
                "LEFT JOIN variants v ON v.id=ci.variant_id WHERE ci.cart_id=?", (cart["id"],)).fetchall()
            if not items:
                raise ShopError("سبد خرید خالی است")
            shipping = con.execute("SELECT * FROM shipping_methods WHERE id=? AND active=1", (shipping_id,)).fetchone()
            if not shipping:
                raise ShopError("روش ارسال انتخاب‌شده معتبر نیست")
            subtotal = 0
            checked = []
            for item in items:
                stock = int(item["variant_stock"] if item["variant_id"] else item["stock"])
                if (not item["active"] or (item["variant_id"] and not item["variant_active"])
                        or (not item["variant_id"] and item["has_variants"])
                        or stock < int(item["quantity"])):
                    raise ShopError(f"موجودی «{item['title']}» کافی نیست یا تنوع غیرفعال شده است", 409, "out_of_stock")
                unit = int(item["price"]) + int(item["price_delta"] or 0)
                if unit < 0:
                    raise ShopError(f"قیمت تنوع «{item['title']}» معتبر نیست", 409, "invalid_price")
                line = unit * int(item["quantity"])
                subtotal += line
                checked.append((item, unit, line))
            coupon = None
            discount = 0
            if coupon_code:
                coupon = con.execute("SELECT * FROM coupons WHERE code=? AND active=1", (coupon_code,)).fetchone()
                if not coupon:
                    raise ShopError("کد تخفیف معتبر نیست")
                now = _now()
                if coupon["starts_at"] and now < coupon["starts_at"]:
                    raise ShopError("زمان استفاده از این کد هنوز نرسیده است")
                if coupon["ends_at"] and now > coupon["ends_at"]:
                    raise ShopError("اعتبار کد تخفیف تمام شده است")
                if coupon["max_uses"] and coupon["used_count"] >= coupon["max_uses"]:
                    raise ShopError("ظرفیت استفاده از کد تخفیف تمام شده است")
                if subtotal < coupon["min_total"]:
                    raise ShopError("مبلغ سبد به حداقل لازم برای کد تخفیف نمی‌رسد")
                discount = min(subtotal, (subtotal * int(coupon["amount"]) + 50) // 100 if coupon["kind"] == "percent" else int(coupon["amount"]))
            offer = self.best_offer(uid, subtotal)
            if offer["discount"] > discount:  # the coupon stays unused
                discount, coupon, coupon_code = offer["discount"], None, ""
                if offer["source"] == "wheel":
                    self._save_wheel(con, uid, 0, self._wheel(uid)[1])
            wrap_cost = 0
            if gift_wrap:
                wrap_cost = self.gift_wrap_price()
                if wrap_cost is None:
                    raise ShopError("بسته‌بندی کادویی فعلاً فعال نیست")
            ship_cost = self.shipping_cost(shipping["cost"], subtotal - discount)
            total = subtotal - discount + ship_cost + wrap_cost
            cur = con.execute(
                "INSERT INTO orders(user_id,status,payment_status,subtotal,discount,shipping_cost,total,coupon_code,"
                "receiver_name,phone,address,postal_code,shipping_title,idempotency_key,note,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uid, "awaiting_payment", "awaiting_receipt", subtotal, discount, ship_cost, total,
                 coupon_code, name, phone, address, postal, shipping["title"], key, note, _now(), _now()))
            oid = cur.lastrowid
            if gift_wrap:
                con.execute("UPDATE orders SET gift_wrap=1,gift_wrap_cost=?,gift_message=? WHERE id=?",
                            (wrap_cost, gift_message, oid))
            # کاهش موجودی و ایجاد snapshot اقلام در یک تراکنش BEGIN IMMEDIATE.
            for item, unit, line in checked:
                if item["variant_id"]:
                    upd = con.execute("UPDATE variants SET stock=stock-? WHERE id=? AND stock>=? AND active=1",
                                      (item["quantity"], item["variant_id"], item["quantity"]))
                else:
                    upd = con.execute("UPDATE products SET stock=stock-? WHERE id=? AND stock>=? AND active=1",
                                      (item["quantity"], item["product_id"], item["quantity"]))
                if upd.rowcount != 1:
                    raise ShopError("موجودی در همین لحظه تغییر کرد؛ سبد را تازه‌سازی کن", 409, "out_of_stock")
                con.execute("INSERT INTO order_items(order_id,product_id,variant_id,product_title,variant_title,unit_price,quantity,line_total) "
                             "VALUES(?,?,?,?,?,?,?,?)",
                             (oid, item["product_id"], item["variant_id"], item["title"], item["variant_title"] or "",
                              unit, item["quantity"], line))
            if coupon:
                con.execute("UPDATE coupons SET used_count=used_count+1 WHERE id=?", (coupon["id"],))
            con.execute("DELETE FROM cart_items WHERE cart_id=?", (cart["id"],))
            con.execute("INSERT INTO idempotency(user_id,request_key,order_id) VALUES(?,?,?)", (uid, key, oid))
        return self.order(uid, oid)

    def order(self, uid, order_id):
        row = self.db.one("SELECT * FROM orders WHERE id=? AND user_id=?", (_as_int(order_id, "order_id", 1), uid))
        if not row:
            raise ShopError("سفارش پیدا نشد", 404, "not_found")
        d = dict(row)
        d["items"] = [dict(x) for x in self.db.all("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (d["id"],))]
        return d

    def my_orders(self, uid, limit=30):
        limit = _as_int(limit, "limit", 1, 50)
        rows = self.db.all("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit))
        out = []
        for r in rows:
            d = dict(r)
            d["items"] = [dict(x) for x in self.db.all("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (d["id"],))]
            d["tracking_code"] = self.db.setting(f"tracking_{d['id']}")
            d["tracking_url"] = post.url(d["tracking_code"])
            out.append(d)
        return out

    def reorder(self, uid, order_id):
        """Put a previous order's items back in the cart at current prices and stock."""
        added, skipped = 0, []
        for item in self.order(uid, order_id)["items"]:
            try:
                self.add_to_cart(uid, item["product_id"], item["quantity"], item["variant_id"])
                added += 1
            except ShopError:
                skipped.append(item["product_title"])
        return {"added": added, "skipped": skipped}

    def submit_receipt(self, uid, order_id, file_id, unique_id):
        oid = _as_int(order_id, "order_id", 1)
        if not file_id or not unique_id:
            raise ShopError("فایل فیش معتبر نیست")
        with self.db.transaction() as con:
            order = con.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, uid)).fetchone()
            if not order:
                raise ShopError("سفارش پیدا نشد", 404, "not_found")
            if order["status"] != "awaiting_payment":
                raise ShopError("این سفارش در وضعیت دریافت فیش نیست", 409, "invalid_state")
            if order["payment_status"] == "pending_review":
                raise ShopError("فیش این سفارش در انتظار بررسی است", 409, "already_submitted")
            try:
                con.execute("INSERT INTO receipts(order_id,user_id,file_id,file_unique_id,status) VALUES(?,?,?,?, 'pending')",
                            (oid, uid, file_id, unique_id))
            except Exception:
                raise ShopError("این فیش قبلاً استفاده شده است", 409, "duplicate_receipt")
            con.execute("UPDATE orders SET payment_status='pending_review',updated_at=? WHERE id=? AND user_id=?",
                         (_now(), oid, uid))
        return self.order(uid, oid)

    def review_receipt(self, admin_id, receipt_id, approve):
        rid = _as_int(receipt_id, "receipt_id", 1)
        with self.db.transaction() as con:
            r = con.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()
            if not r or r["status"] != "pending":
                raise ShopError("این فیش قبلاً بررسی شده یا وجود ندارد", 409, "already_reviewed")
            order = con.execute("SELECT * FROM orders WHERE id=?", (r["order_id"],)).fetchone()
            if not order or order["payment_status"] != "pending_review":
                raise ShopError("وضعیت سفارش با بررسی فیش سازگار نیست", 409, "invalid_state")
            status = "approved" if approve else "rejected"
            con.execute("UPDATE receipts SET status=?,reviewed_by=?,reviewed_at=? WHERE id=? AND status='pending'",
                        (status, admin_id, _now(), rid))
            con.execute("UPDATE orders SET payment_status=?,status=?,updated_at=? WHERE id=?",
                        (status, "confirmed" if approve else "awaiting_payment", _now(), r["order_id"]))
            con.execute("INSERT INTO audit_log(actor_id,action,object_type,object_id,details) VALUES(?,?,?,?,?)",
                        (admin_id, "receipt_approve" if approve else "receipt_reject", "order", r["order_id"], ""))
        return self.db.one("SELECT * FROM orders WHERE id=?", (r["order_id"],))

    def admin_order(self, order_id):
        row = self.db.one("SELECT o.*,u.username,u.first_name FROM orders o JOIN users u ON u.user_id=o.user_id WHERE o.id=?",
                          (_as_int(order_id, "order_id", 1),))
        if not row:
            raise ShopError("سفارش پیدا نشد", 404, "not_found")
        d = dict(row)
        d["items"] = [dict(x) for x in self.db.all("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (d["id"],))]
        return d

    def orders_for_admin(self, status=None, limit=30):
        limit = _as_int(limit, "limit", 1, 100)
        if status:
            rows = self.db.all("SELECT o.*,u.username,u.first_name FROM orders o JOIN users u ON u.user_id=o.user_id WHERE o.status=? ORDER BY o.id DESC LIMIT ?",
                               (status, limit))
        else:
            rows = self.db.all("SELECT o.*,u.username,u.first_name FROM orders o JOIN users u ON u.user_id=o.user_id ORDER BY o.id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def pending_receipt_orders(self, limit=10):
        """Oldest waiting receipt first, independent of how many newer orders exist."""
        return self.db.all(
            "SELECT o.*,u.username,u.first_name FROM orders o LEFT JOIN users u ON u.user_id=o.user_id "
            "JOIN (SELECT order_id,MIN(id) first_receipt FROM receipts WHERE status='pending' GROUP BY order_id) r "
            "ON r.order_id=o.id WHERE o.payment_status='pending_review' ORDER BY r.first_receipt LIMIT ?",
            (int(limit),))

    @staticmethod
    def _release_order_inventory(con, order):
        items = con.execute("SELECT * FROM order_items WHERE order_id=?", (order["id"],)).fetchall()
        for item in items:
            if item["variant_id"]:
                # Never credit a variant reservation to base stock if the
                # variant row was removed manually; that would create phantom stock.
                con.execute("UPDATE variants SET stock=stock+? WHERE id=?",
                            (item["quantity"], item["variant_id"]))
            else:
                con.execute("UPDATE products SET stock=stock+? WHERE id=?",
                            (item["quantity"], item["product_id"]))
        if order["coupon_code"]:
            con.execute("UPDATE coupons SET used_count=CASE WHEN used_count>0 THEN used_count-1 ELSE 0 END WHERE code=?",
                        (order["coupon_code"],))

    def cancel_order(self, user_id, order_id):
        """Allow the buyer to cancel only an unpaid order with no receipt under review."""
        oid = _as_int(order_id, "order_id", 1)
        with self.db.transaction() as con:
            order = con.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, user_id)).fetchone()
            if not order:
                raise ShopError("سفارش پیدا نشد", 404, "not_found")
            if order["status"] != "awaiting_payment" or order["payment_status"] == "pending_review":
                raise ShopError("این سفارش در حال حاضر قابل لغو نیست", 409, "invalid_state")
            con.execute("UPDATE orders SET status='cancelled',payment_status='cancelled',updated_at=? WHERE id=?",
                        (_now(), oid))
            self._release_order_inventory(con, order)
            con.execute("INSERT INTO audit_log(actor_id,action,object_type,object_id,details) VALUES(?,?,?,?,?)",
                        (user_id, "order_cancel", "order", oid, "buyer_cancelled"))
        return self.order(user_id, oid)

    def transition_order(self, admin_id, order_id, new_status):
        transitions = {
            "awaiting_payment": {"cancelled"},
            "confirmed": {"processing", "cancelled"},
            "processing": {"shipped", "cancelled"},
            "shipped": {"delivered"},
        }
        with self.db.transaction() as con:
            order = con.execute("SELECT * FROM orders WHERE id=?", (_as_int(order_id, "order_id", 1),)).fetchone()
            if not order:
                raise ShopError("سفارش پیدا نشد", 404, "not_found")
            if new_status not in transitions.get(order["status"], set()):
                raise ShopError("تغییر وضعیت سفارش مجاز نیست", 409, "invalid_transition")
            if new_status == "cancelled" and order["payment_status"] == "pending_review":
                raise ShopError("تا زمان بررسی فیش، لغو سفارش مجاز نیست", 409, "payment_under_review")
            con.execute("UPDATE orders SET status=?,payment_status=CASE WHEN ?='cancelled' THEN 'cancelled' ELSE payment_status END,updated_at=? WHERE id=?",
                        (new_status, new_status, _now(), order["id"]))
            if new_status == "cancelled":
                self._release_order_inventory(con, order)
            con.execute("INSERT INTO audit_log(actor_id,action,object_type,object_id,details) VALUES(?,?,?,?,?)",
                        (admin_id, "order_status", "order", order["id"], new_status))
        return self.admin_order(order_id)

    def admin_stats(self):
        total = self.db.one("SELECT COUNT(*) c,COALESCE(SUM(total),0) revenue FROM orders WHERE payment_status='approved'")
        pending = self.db.one("SELECT COUNT(*) c FROM orders WHERE payment_status='pending_review'")["c"]
        products = self.db.one("SELECT COUNT(*) c FROM products WHERE active=1")["c"]
        users = self.db.one("SELECT COUNT(*) c FROM users")["c"]
        return {"orders": total["c"], "revenue": total["revenue"], "pending_receipts": pending,
                "products": products, "users": users}

    # ------------------------------------------------------------- favourites
    def favorite_products(self, uid):
        rows = self.db.all(
            "SELECT p.*, (SELECT id FROM product_images i WHERE i.product_id=p.id ORDER BY sort_order,id LIMIT 1) image_id "
            f"FROM favorites f JOIN products p ON p.id=f.product_id WHERE f.user_id=? AND {VISIBLE} ORDER BY f.created_at DESC", (uid,))
        return [self._product_row(r) for r in rows]

    def toggle_favorite(self, uid, product_id):
        pid = _as_int(product_id, "product_id", 1)
        with self.db.transaction() as con:
            if not con.execute("SELECT 1 FROM products WHERE id=? AND active=1", (pid,)).fetchone():
                raise ShopError("محصول پیدا نشد", 404, "not_found")
            row = con.execute("SELECT 1 FROM favorites WHERE user_id=? AND product_id=?", (uid, pid)).fetchone()
            if row:
                con.execute("DELETE FROM favorites WHERE user_id=? AND product_id=?", (uid, pid))
                return False
            con.execute("INSERT INTO favorites(user_id,product_id) VALUES(?,?)", (uid, pid))
            return True

    def add_stock_alert(self, uid, product_id):
        p = self.product(product_id)
        if p["stock"] > 0:
            raise ShopError("این محصول همین حالا موجود است", 409, "in_stock")
        with self.db.transaction() as con:
            con.execute("INSERT OR IGNORE INTO stock_alerts(user_id,product_id) VALUES(?,?)", (uid, p["id"]))

    def due_stock_alerts(self, limit=25):
        out = []
        for r in self.db.all("SELECT a.user_id,a.product_id FROM stock_alerts a "
                             f"JOIN products p ON p.id=a.product_id WHERE {VISIBLE}"):
            p = self.product(r["product_id"])
            if p["stock"] > 0:
                out.append((r["user_id"], p["id"], p["title"]))
                if len(out) >= limit:
                    break
        return out

    def clear_stock_alert(self, uid, product_id):
        with self.db.transaction() as con:
            con.execute("DELETE FROM stock_alerts WHERE user_id=? AND product_id=?", (uid, product_id))

    def _can_review(self, uid, pid):
        return bool(self.db.one(
            "SELECT 1 FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.user_id=? AND oi.product_id=? "
            "AND o.status IN ('confirmed','processing','shipped','delivered')", (uid, pid)))

    def reviews(self, uid, product_id):
        pid = _as_int(product_id, "product_id", 1)
        s = self.db.one("SELECT COUNT(*) c, AVG(rating) a FROM reviews WHERE product_id=?", (pid,))
        rows = self.db.all(
            "SELECT r.rating,r.comment,u.first_name name FROM reviews r LEFT JOIN users u ON u.user_id=r.user_id "
            "WHERE r.product_id=? ORDER BY r.created_at DESC LIMIT 10", (pid,))
        return {"count": s["c"], "average": round(s["a"] or 0, 1), "items": [dict(r) for r in rows],
                "can_review": self._can_review(uid, pid)}

    def save_review(self, uid, product_id, rating, comment=""):
        pid = self.product(product_id)["id"]
        rating = _as_int(rating, "rating", 1, 5)
        if not self._can_review(uid, pid):
            raise ShopError("فقط خریداران این محصول می‌توانند نظر بدهند", 403, "not_buyer")
        with self.db.transaction() as con:
            con.execute("INSERT OR REPLACE INTO reviews(user_id,product_id,rating,comment) VALUES(?,?,?,?)",
                        (uid, pid, rating, str(comment or "").strip()[:500]))
