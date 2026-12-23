# -*- coding: utf-8 -*-
"""Mother-server routes for all shop mini apps. Child shop bots never host Flask."""

import functools
import hashlib
import os
import tempfile
import threading
import time
from pathlib import Path

import requests
from flask import Blueprint, current_app, g, jsonify, request, send_file, send_from_directory

from token_crypto import dec as decrypt_token
from .auth import AuthError, validate_init_data
from .db import ShopDB
from .service import ShopError, ShopService
from . import gift, gift_plus

STATIC_DIR = Path(__file__).with_name("static")
_DB_CACHE = {}
_DB_LOCK = threading.RLock()
_RATE = {}
_RATE_LOCK = threading.Lock()
INITDATA_MAX_AGE = max(60, int(os.getenv("SHOP_INITDATA_MAX_AGE", "86400") or "86400"))


def _limit(key, limit=90, window=60):
    now = time.monotonic()
    with _RATE_LOCK:
        hits = [t for t in _RATE.get(key, []) if now - t < window]
        if len(hits) >= limit:
            _RATE[key] = hits
            return False
        hits.append(now)
        _RATE[key] = hits
        if len(_RATE) > 5000:
            for k in list(_RATE)[:1000]:
                _RATE.pop(k, None)
        return True


def _factory():
    import bot_factory
    return bot_factory


def _store(shop_id):
    factory = _factory()
    row = factory.db_exec("SELECT * FROM child_bots WHERE id=? AND product='shop' AND status='active'", (shop_id,), fetchone=True)
    if not row:
        return None
    import bot_factory
    if hasattr(bot_factory, "_row_product"):   # فقط روی ربات مادرِ واقعی
        import seller_verify
        if seller_verify.blocked(row):
            return None
    root = Path(factory.CHILD_ROOT).resolve()
    store_dir = (root / str(int(shop_id))).resolve()
    if root not in store_dir.parents:
        return None
    db_path = store_dir / factory.PRODUCTS["shop"]["db_name"]
    try:
        token = decrypt_token(row["token"])
    except Exception:
        return None
    if not token:
        return None
    with _DB_LOCK:
        db = _DB_CACHE.get(str(db_path))
        if db is None:
            db = ShopDB(db_path)
            db.init()
            _DB_CACHE[str(db_path)] = db
    return {"row": row, "token": token, "db": db, "dir": store_dir}


def _api_error(status, code, message):
    return jsonify({"error": {"code": code, "message": message}}), status


def create_blueprint():
    bp = Blueprint("shop_web", __name__, url_prefix="/shop")

    @bp.before_request
    def _body_limit():
        request.max_content_length = 64 * 1024

    @bp.after_request
    def _security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if "/api/" in request.path:
            resp.headers["Cache-Control"] = "no-store"
        else:
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://telegram.org; "
                "style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: blob:; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'; "
                "frame-ancestors https://web.telegram.org https://*.telegram.org https://t.me"
            )
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    @bp.route("/<int:shop_id>/")
    def index(shop_id):
        if not _store(shop_id):
            return "این فروشگاه فعال نیست یا پیدا نشد.", 404
        return send_from_directory(STATIC_DIR, "index.html")

    @bp.route("/static/<path:filename>")
    def static_files(filename):
        return send_from_directory(STATIC_DIR, filename)

    def _proxy_telegram_image(store, file_id, cache_name):
        cache_dir = store["dir"] / "media-cache"
        cache_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
        cache_file = cache_dir / f"{cache_name}.bin"
        mime_file = cache_dir / f"{cache_name}.mime"
        if not cache_file.exists():
            tmp = None
            try:
                r = requests.get(f"https://api.telegram.org/bot{store['token']}/getFile",
                                 params={"file_id": file_id}, timeout=12)
                data = r.json()
                if not data.get("ok"):
                    return None
                file_path = data["result"]["file_path"]
                url = f"https://api.telegram.org/file/bot{store['token']}/{file_path}"
                with requests.get(url, stream=True, timeout=20) as image_resp:
                    image_resp.raise_for_status()
                    mime = (image_resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].lower()
                    if mime not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
                        mime = "image/jpeg"
                    total = 0
                    # One temp file per request: concurrent requests must not share it.
                    fd, name = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")
                    tmp = Path(name)
                    with os.fdopen(fd, "wb") as out:
                        for chunk in image_resp.iter_content(64 * 1024):
                            if not chunk:
                                continue
                            total += len(chunk)
                            if total > 20 * 1024 * 1024:
                                raise ValueError("image too large")
                            out.write(chunk)
                    mime_file.write_text(mime, encoding="ascii")
                    os.replace(tmp, cache_file)
            except Exception as exc:
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                # Never log the message/traceback: requests puts the bot token (in the URL) there.
                current_app.logger.error("shop image proxy failed shop=%s key=%s error=%s",
                                         store["row"]["id"], cache_name, type(exc).__name__)
                return None
        try:
            mime = mime_file.read_text(encoding="ascii") if mime_file.exists() else "image/jpeg"
        except OSError:
            mime = "image/jpeg"
        response = send_file(cache_file, mimetype=mime, conditional=True, max_age=86400)
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    @bp.route("/<int:shop_id>/media/<int:image_id>")
    def media(shop_id, image_id):
        store = _store(shop_id)
        if not store:
            return "یافت نشد", 404
        row = store["db"].one(
            "SELECT i.file_id FROM product_images i JOIN products p ON p.id=i.product_id "
            "WHERE i.id=? AND p.active=1", (image_id,))
        if not row:
            return "یافت نشد", 404
        response = _proxy_telegram_image(store, row["file_id"], f"product-{image_id}")
        return response if response is not None else ("بارگذاری تصویر ناموفق بود", 502)

    @bp.route("/<int:shop_id>/asset/<asset_name>")
    def asset(shop_id, asset_name):
        if asset_name not in ("banner", "logo"):
            return "یافت نشد", 404
        store = _store(shop_id)
        if not store:
            return "یافت نشد", 404
        file_id = store["db"].setting(f"{asset_name}_file_id")
        if not file_id:
            return "یافت نشد", 404
        cache_key = f"{asset_name}-{hashlib.sha256(file_id.encode()).hexdigest()[:12]}"
        response = _proxy_telegram_image(store, file_id, cache_key)
        return response if response is not None else ("بارگذاری تصویر ناموفق بود", 502)

    def protected(fn):
        @functools.wraps(fn)
        def wrapper(shop_id, *args, **kwargs):
            store = _store(shop_id)
            if not store:
                return _api_error(404, "shop_not_found", "فروشگاه فعال نیست")
            header = request.headers.get("Authorization", "")
            init_data = header[4:] if header.lower().startswith("tma ") else ""
            try:
                user = validate_init_data(init_data, store["token"], INITDATA_MAX_AGE)
            except AuthError as exc:
                return _api_error(401, "unauthorized", str(exc))
            uid = int(user["id"])
            if not _limit(f"{shop_id}:{uid}"):
                return _api_error(429, "rate_limited", "درخواست‌ها بیش‌ازحد سریع هستند")
            store["db"].execute(
                "INSERT INTO users(user_id,username,first_name,created_at,last_seen) VALUES(?,?,?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,first_name=excluded.first_name,last_seen=CURRENT_TIMESTAMP",
                (uid, str(user.get("username") or "")[:64], str(user.get("first_name") or "")[:128], time.strftime("%Y-%m-%d %H:%M:%S")))
            store["db"].execute("INSERT OR IGNORE INTO carts(user_id) VALUES(?)", (uid,))
            if store["db"].setting("kyc_required") == "1":
                return _api_error(503, "paused", "فروش این فروشگاه موقتاً بسته است. هیچ وجهی واریز نکنید. "
                                                 "برای پیگیری سفارش‌های قبلی به ربات فروشگاه پیام دهید.")
            g.shop_id, g.shop_store, g.shop_user = shop_id, store, user
            try:
                return fn(shop_id, *args, **kwargs)
            except ShopError as exc:
                return _api_error(exc.status, exc.code, exc.message)
            except (TypeError, ValueError):
                return _api_error(400, "bad_param", "اطلاعات ارسالی معتبر نیست")
        return wrapper

    def service():
        return ShopService(g.shop_store["db"])

    @bp.route("/<int:shop_id>/api/meta")
    @protected
    def api_meta(shop_id):
        data = service().meta()
        settings = data["settings"]
        logo_id = g.shop_store["db"].setting("logo_file_id")
        banner_id = g.shop_store["db"].setting("banner_file_id")
        settings["logo_url"] = (f"/shop/{shop_id}/asset/logo?v={hashlib.sha256(logo_id.encode()).hexdigest()[:12]}" if logo_id else "")
        settings["banner_url"] = (f"/shop/{shop_id}/asset/banner?v={hashlib.sha256(banner_id.encode()).hexdigest()[:12]}" if banner_id else "")
        settings["card_number"] = g.shop_store["db"].setting("card_number")
        settings["card_holder"] = g.shop_store["db"].setting("card_holder")
        settings["payment_instructions"] = g.shop_store["db"].setting("payment_instructions")
        settings["gift_wrap_price"] = service().gift_wrap_price()
        settings["free_shipping_min"] = service().free_shipping_min()
        data["user"] = {"id": g.shop_user["id"], "first_name": g.shop_user.get("first_name", "")}
        data["bot"] = {"username": g.shop_store["row"]["bot_username"] or ""}
        return jsonify(data)

    @bp.route("/<int:shop_id>/api/products")
    @protected
    def api_products(shop_id):
        return jsonify(service().list_products(
            category_id=request.args.get("category", type=int), q=request.args.get("q", ""),
            page=request.args.get("page", 1, type=int), limit=request.args.get("limit", 12, type=int),
            sort=request.args.get("sort", "new"),
            in_stock=request.args.get("in_stock") == "1",
            on_sale=request.args.get("on_sale") == "1",
            min_price=request.args.get("min_price", type=int), max_price=request.args.get("max_price", type=int)))

    @bp.route("/<int:shop_id>/api/products/<int:product_id>")
    @protected
    def api_product(shop_id, product_id):
        return jsonify(service().product(product_id))

    @bp.route("/<int:shop_id>/api/cart", methods=["GET", "POST"])
    @protected
    def api_cart(shop_id):
        svc = service()
        if request.method == "GET":
            return jsonify(svc.cart(g.shop_user["id"]))
        body = request.get_json(silent=True) or {}
        return jsonify(svc.add_to_cart(g.shop_user["id"], body.get("product_id"), body.get("quantity", 1), body.get("variant_id")))

    @bp.route("/<int:shop_id>/api/cart/<int:item_id>", methods=["PATCH", "DELETE"])
    @protected
    def api_cart_item(shop_id, item_id):
        svc = service()
        if request.method == "DELETE":
            return jsonify(svc.remove_cart_item(g.shop_user["id"], item_id))
        body = request.get_json(silent=True) or {}
        return jsonify(svc.set_cart_quantity(g.shop_user["id"], item_id, body.get("quantity")))

    @bp.route("/<int:shop_id>/api/shipping")
    @protected
    def api_shipping(shop_id):
        return jsonify({"methods": service().shipping_methods()})

    @bp.route("/<int:shop_id>/api/offers")
    @protected
    def api_offers(shop_id):
        uid = g.shop_user["id"]
        offer = service().best_offer(uid, service().cart(uid)["subtotal"])
        return jsonify({**offer, "can_spin": service().can_spin(uid)})

    @bp.route("/<int:shop_id>/api/wheel", methods=["POST"])
    @protected
    def api_wheel(shop_id):
        return jsonify({"percent": service().spin_wheel(g.shop_user["id"])})

    @bp.route("/<int:shop_id>/api/coupon", methods=["POST"])
    @protected
    def api_coupon(shop_id):
        body = request.get_json(silent=True) or {}
        cart = service().cart(g.shop_user["id"])
        return jsonify(service().check_coupon(g.shop_user["id"], body.get("code"), cart["subtotal"]))

    @bp.route("/<int:shop_id>/api/checkout", methods=["POST"])
    @protected
    def api_checkout(shop_id):
        body = request.get_json(silent=True) or {}
        return jsonify(service().create_order(g.shop_user["id"], body))

    @bp.route("/<int:shop_id>/api/orders")
    @protected
    def api_orders(shop_id):
        return jsonify({"orders": service().my_orders(g.shop_user["id"])})

    @bp.route("/<int:shop_id>/api/orders/<int:order_id>/cancel", methods=["POST"])
    @protected
    def api_cancel_order(shop_id, order_id):
        return jsonify(service().cancel_order(g.shop_user["id"], order_id))

    @bp.route("/<int:shop_id>/api/orders/<int:order_id>/reorder", methods=["POST"])
    @protected
    def api_reorder(shop_id, order_id):
        return jsonify(service().reorder(g.shop_user["id"], order_id))

    @bp.route("/<int:shop_id>/api/favorites")
    @protected
    def api_favorites(shop_id):
        return jsonify({"items": service().favorite_products(g.shop_user["id"])})

    @bp.route("/<int:shop_id>/api/favorites/<int:product_id>", methods=["POST"])
    @protected
    def api_favorite(shop_id, product_id):
        return jsonify({"favorite": service().toggle_favorite(g.shop_user["id"], product_id)})

    @bp.route("/<int:shop_id>/api/products/<int:product_id>/alert", methods=["POST"])
    @protected
    def api_stock_alert(shop_id, product_id):
        service().add_stock_alert(g.shop_user["id"], product_id)
        return jsonify({"ok": True})

    @bp.route("/<int:shop_id>/api/products/<int:product_id>/reviews", methods=["GET", "POST"])
    @protected
    def api_reviews(shop_id, product_id):
        svc = service()
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            svc.save_review(g.shop_user["id"], product_id, body.get("rating"), body.get("comment"))
        return jsonify(svc.reviews(g.shop_user["id"], product_id))

    @bp.route("/<int:shop_id>/api/gift/options", methods=["GET"])
    @protected
    def api_gift_options(shop_id):
        if g.shop_store["db"].setting("maintenance") == "1":
            return _api_error(503, "maintenance", "فروشگاه موقتاً در حال به‌روزرسانی است")
        return jsonify({
            "recipients": gift.RECIPIENTS, "ages": gift.AGES, "occasions": gift.OCCASIONS,
            "interests": gift.INTERESTS, "budgets": gift.budget_options(g.shop_store["db"]),
            "genders": gift.GENDERS, "age_choices": gift.AGE_CHOICES,
        })

    @bp.route("/<int:shop_id>/api/gift/parse", methods=["POST"])
    @protected
    def api_gift_parse(shop_id):
        if g.shop_store["db"].setting("maintenance") == "1":
            return _api_error(503, "maintenance", "فروشگاه موقتاً در حال به‌روزرسانی است")
        body = request.get_json(silent=True)
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not 2 <= len(text.strip()) <= 300:
            return _api_error(400, "bad_param", "یک جمله‌ی کوتاه بنویس")
        return jsonify(gift.parse_request(text, gift.library(g.shop_store["db"])))

    @bp.route("/<int:shop_id>/api/gift/suggest", methods=["POST"])
    @protected
    def api_gift_suggest(shop_id):
        if g.shop_store["db"].setting("maintenance") == "1":
            return _api_error(503, "maintenance", "فروشگاه موقتاً در حال به‌روزرسانی است")
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _api_error(400, "bad_param", "اطلاعات کادویاب معتبر نیست")
        recipient, age, occasion = body.get("recipient"), body.get("age"), body.get("occasion")
        interests = body.get("interests", [])
        budget_max = body.get("budget_max")
        offset = body.get("offset", 0)
        if (not isinstance(recipient, str) or recipient not in gift.RECIPIENTS
                or not isinstance(age, str) or age not in gift.AGES
                or not isinstance(occasion, str) or occasion not in gift.OCCASIONS):
            return _api_error(400, "bad_param", "مخاطب، سن یا مناسبت معتبر نیست")
        if recipient in ("girl", "boy") and age not in ("child", "teen"):
            return _api_error(400, "bad_param", "برای دختربچه و پسربچه فقط سن کودک یا نوجوان مجاز است")
        if recipient in ("woman", "man") and age not in ("18_30", "31_50", "50_plus"):
            return _api_error(400, "bad_param", "برای خانم و آقا گروه سنی بزرگسال انتخاب کن")
        if not isinstance(interests, list) or len(interests) > 3 or any(not isinstance(x, str) or x not in gift.INTERESTS for x in interests):
            return _api_error(400, "bad_param", "حداکثر سه علاقه‌ی معتبر انتخاب کن")
        if budget_max is not None and (isinstance(budget_max, bool) or not isinstance(budget_max, int) or budget_max < 0 or budget_max > 10**9):
            return _api_error(400, "bad_param", "بودجه معتبر نیست")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or offset > 100:
            return _api_error(400, "bad_param", "شماره صفحه معتبر نیست")
        db = g.shop_store["db"]
        ranked = gift.recommend(db, recipient, age, occasion, interests, budget_max, limit=5, offset=offset)
        items = []
        svc = service()
        for item in ranked["items"]:
            try:
                product = svc.product(item["product_id"])
            except ShopError:
                continue
            if product["stock"] <= 0:
                continue
            if product["variants"]:
                prices = [int(product["price"]) + int(v["price_delta"] or 0)
                          for v in product["variants"] if int(v["stock"] or 0) > 0]
            else:
                prices = [int(product["price"])] if product["stock"] > 0 else []
            prices = [x for x in prices if x >= 0 and (budget_max is None or x <= budget_max)]
            if not prices:
                continue
            product["display_price"] = min(prices)
            product["image_id"] = product["images"][0]["id"] if product["images"] else None
            items.append({
                "product_id": product["id"], "id": product["id"], "title": product["title"],
                "price": product["display_price"], "display_price": product["display_price"],
                "price_varies": bool(product["price_varies"]), "stock": product["stock"],
                "image_id": product["image_id"], "description": product["description"][:120],
                "score": item["score"], "reasons": item["reasons"],
            })
        return jsonify({"items": items, "relaxed": ranked["relaxed"],
                        "has_more": ranked["has_more"], "total": ranked["total"]})

    def _answers(body):
        """فقط پنج کلید شناخته‌شده؛ اعتبارسنجی با خودِ recommend."""
        raw = body.get("answers") if isinstance(body, dict) else None
        if not isinstance(raw, dict):
            raise ShopError("اطلاعات کادویاب معتبر نیست")
        answers = {k: raw.get(k) for k in ("recipient", "age", "occasion", "interests", "budget_max")}
        try:
            gift.recommend(g.shop_store["db"], **answers, limit=1)
        except (ValueError, TypeError):
            raise ShopError("اطلاعات کادویاب معتبر نیست")
        return answers

    @bp.route("/<int:shop_id>/api/gift/extra", methods=["POST"])
    @protected
    def api_gift_extra(shop_id):
        db, body = g.shop_store["db"], request.get_json(silent=True)
        if db.setting("maintenance") == "1":
            return _api_error(503, "maintenance", "فروشگاه موقتاً در حال به‌روزرسانی است")
        answers = _answers(body)
        items, total = gift_plus.candidates(db, answers), None
        if body.get("action") == "pack":
            chosen, total = gift_plus.build_pack(items, answers["budget_max"])
        else:
            one = gift_plus.surprise(items, body.get("previous"))
            chosen = [one] if one else []
        return jsonify({"total": total, "items": [
            {"id": i["product_id"], "title": service().product(i["product_id"])["title"],
             "price": i["display_price"]} for i in chosen]})

    @bp.route("/<int:shop_id>/api/gift/reminders", methods=["GET", "POST"])
    @protected
    def api_gift_reminders(shop_id):
        db, uid = g.shop_store["db"], g.shop_user["id"]
        if request.method == "POST":
            body = request.get_json(silent=True)
            answers = _answers(body)
            parsed = gift_plus.parse_reminder(str(body.get("text") or "")[:80])
            if not parsed:
                raise ShopError("این‌طور بنویس: مامان ۱۵ مهر")
            if not gift_plus.add_reminder(db, uid, *parsed, answers):
                raise ShopError("حداکثر ۱۰ یادآور می‌توانی داشته باشی")
        rows = db.all("SELECT id,name,month,day FROM gift_reminders WHERE user_id=? ORDER BY month,day", (uid,))
        return jsonify({"items": [{"id": r["id"], "name": r["name"], "day": r["day"],
                                   "month": gift_plus.MONTHS[r["month"] - 1]} for r in rows]})

    @bp.route("/<int:shop_id>/api/gift/reminders/<int:rid>", methods=["DELETE"])
    @protected
    def api_gift_reminder_delete(shop_id, rid):
        g.shop_store["db"].execute("DELETE FROM gift_reminders WHERE id=? AND user_id=?", (rid, g.shop_user["id"]))
        return jsonify({"ok": True})

    return bp


def register_shop_web(flask_app):
    """Register the single public shop web app on the mother Flask process only."""
    if any(getattr(bp, "name", "") == "shop_web" for bp in flask_app.blueprints.values()):
        return
    flask_app.register_blueprint(create_blueprint())
