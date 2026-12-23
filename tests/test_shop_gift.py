"""Smart gift finder: ranking, stock/budget, backup, admin boundaries and mini-app API."""

import importlib
import json
import sys
from unittest.mock import MagicMock

import pytest

from shop_bot import ai, backup, gift
from shop_bot.db import ShopDB


def make_db(tmp_path, name="gift.db"):
    db = ShopDB(tmp_path / name)
    db.init()
    return db


def add_product(db, title="هدیه", description="", price=1000, stock=5,
                category_id=None, featured=0, active=1):
    return db.execute(
        "INSERT INTO products(title,description,category_id,price,stock,featured,active) "
        "VALUES(?,?,?,?,?,?,?)",
        (title, description, category_id, price, stock, featured, active),
    )


def tag(db, product_id, kind, value):
    db.execute("INSERT INTO product_gift_tags(product_id,kind,value) VALUES(?,?,?)",
               (product_id, kind, value))


def test_scoring_weights_reasons_and_deterministic_order(tmp_path):
    db = make_db(tmp_path)
    product_id = add_product(db, "عطر ویژه", featured=1)
    for kind, value in (("recipient", "woman"), ("age", "31_50"),
                        ("occasion", "birthday"), ("interest", "beauty")):
        tag(db, product_id, kind, value)
    db.execute("INSERT INTO users(user_id) VALUES(77)")
    order_id = db.execute(
        "INSERT INTO orders(user_id,status,idempotency_key) VALUES(?,?,?)",
        (77, "delivered", "gift-best-seller"),
    )
    db.execute(
        "INSERT INTO order_items(order_id,product_id,product_title,unit_price,quantity,line_total) "
        "VALUES(?,?,?,?,?,?)", (order_id, product_id, "عطر ویژه", 1000, 2, 2000),
    )

    args = dict(recipient="woman", age="31_50", occasion="birthday",
                interests=["beauty"], budget_max=1500)
    result = gift.recommend(db, **args)
    again = gift.recommend(db, **args)

    assert result == again
    assert result["items"][0]["product_id"] == product_id
    assert result["items"][0]["score"] == sum(gift.WEIGHTS.values())
    assert result["items"][0]["reasons"] == [
        "مناسب برای خانم", "متناسب با گروه سنی ۳۱ تا ۵۰ سال", "مناسب تولد",
        "هم‌راستا با علاقه‌ی زیبایی", "پیشنهاد ویژه‌ی فروشگاه", "از محصولات پرفروش",
        "در بودجه‌ی شما",
    ]


def test_variant_budget_uses_only_active_in_stock_variant_prices(tmp_path):
    db = make_db(tmp_path)
    product_id = add_product(db, "ساعت", price=5000, stock=0)
    tag(db, product_id, "age", "18_30")
    db.execute("INSERT INTO variants(product_id,title,price_delta,stock,active) VALUES(?,?,?,?,?)",
               (product_id, "ناموجود ارزان", -4000, 0, 1))
    db.execute("INSERT INTO variants(product_id,title,price_delta,stock,active) VALUES(?,?,?,?,?)",
               (product_id, "موجود ۶۰۰۰", 1000, 4, 1))
    db.execute("INSERT INTO variants(product_id,title,price_delta,stock,active) VALUES(?,?,?,?,?)",
               (product_id, "موجود ۷۰۰۰", 2000, 2, 1))
    db.execute("INSERT INTO variants(product_id,title,price_delta,stock,active) VALUES(?,?,?,?,?)",
               (product_id, "غیرفعال", -4500, 9, 0))

    assert gift.recommend(db, "any", "18_30", "none", [], 5999)["items"] == []
    found = gift.recommend(db, "any", "18_30", "none", [], 6000)["items"]
    assert found and found[0]["product_id"] == product_id
    assert found[0]["display_price"] == 6000
    caps = [x["value"] for x in gift.budget_options(db)]
    assert 1000 not in caps
    assert 6000 in caps and 7000 in caps

    db.execute("UPDATE variants SET stock=0 WHERE product_id=?", (product_id,))
    assert gift.recommend(db, "any", "18_30", "none", [], None)["items"] == []


def test_relaxes_interest_then_occasion_then_age_and_reports_each(tmp_path):
    db = make_db(tmp_path)
    product_id = add_product(db, "ست هدیه")
    for kind, value in (("recipient", "woman"), ("age", "18_30"),
                        ("occasion", "birthday"), ("interest", "beauty")):
        tag(db, product_id, kind, value)

    result = gift.recommend(db, "woman", "31_50", "yalda", ["technology"], None)
    assert [x["product_id"] for x in result["items"]] == [product_id]
    assert result["relaxed"] == ["interest", "occasion", "age"]
    reasons = result["items"][0]["reasons"]
    assert "مناسب برای خانم" in reasons
    assert not any("یلدا" in x or "فناوری" in x or "گروه سنی" in x for x in reasons)


def test_persian_normalization_whole_word_and_half_space_fallback(tmp_path):
    db = make_db(tmp_path)
    false_match = add_product(db, "کتابخانه چوبی")
    true_match = add_product(db, "هدیه هنری", "كتاب و مراقبت‌پوست")
    tag(db, false_match, "age", "18_30")
    tag(db, true_match, "age", "18_30")

    book = gift.recommend(db, "any", "18_30", "none", ["book_art"], None)
    assert [x["product_id"] for x in book["items"]] == [true_match]
    beauty = gift.recommend(db, "any", "18_30", "none", ["beauty"], None)
    assert [x["product_id"] for x in beauty["items"]] == [true_match]


def test_age_options_are_compatible_and_bad_combinations_rejected(tmp_path):
    db = make_db(tmp_path)
    add_product(db)
    with pytest.raises(ValueError):
        gift.recommend(db, "girl", "31_50", "birthday")
    with pytest.raises(ValueError):
        gift.recommend(db, "woman", "child", "birthday")


def test_hidden_product_and_hidden_category_are_not_candidates(tmp_path):
    db = make_db(tmp_path)
    hidden_category = db.execute("INSERT INTO categories(title,active) VALUES(?,0)", ("مخفی",))
    add_product(db, "دسته مخفی", category_id=hidden_category)
    add_product(db, "محصول غیرفعال", active=0)
    assert gift.recommend(db, "any", "18_30", "none")["items"] == []
    assert gift.budget_options(db) == []



def test_category_diversity_prefers_other_categories_before_third_same_category(tmp_path):
    db = make_db(tmp_path)
    cat_a = db.execute("INSERT INTO categories(title) VALUES('دسته الف')")
    cat_b = db.execute("INSERT INTO categories(title) VALUES('دسته ب')")
    same_category = [add_product(db, f"محصول الف {i}", category_id=cat_a, featured=1) for i in range(3)]
    other_category = add_product(db, "محصول ب", category_id=cat_b)
    for pid in same_category + [other_category]:
        tag(db, pid, "age", "18_30")
        tag(db, pid, "interest", "beauty")

    result = gift.recommend(db, "any", "18_30", "none", ["beauty"], None, limit=4)
    ids = [x["product_id"] for x in result["items"]]
    categories = [db.one("SELECT category_id FROM products WHERE id=?", (pid,))["category_id"] for pid in ids]
    assert categories[:3].count(cat_a) == 2
    assert categories[:3].count(cat_b) == 1
    assert set(ids) == set(same_category + [other_category])


def test_gift_ai_context_is_small_private_and_only_accepts_sent_ids(monkeypatch):
    seen = {}
    monkeypatch.setattr(ai, "_providers", lambda: iter([("test", "https://example.invalid", "", {})]))

    def fake_call(url, key, body, messages):
        seen["messages"] = messages
        return json.dumps({"answer": "این دو مورد را مقایسه کن.", "product_ids": [10, 999]}, ensure_ascii=False)

    monkeypatch.setattr(ai, "_call", fake_call)
    answer, ids = ai.ask_gift_choice(
        123, {"recipient": "خانم", "age": "۳۱ تا ۵۰", "occasion": "تولد",
              "interests": ["زیبایی"], "budget_max": 500000},
        [{"id": 10, "name": "عطر", "price": 250000, "about": "رایحه ملایم"},
         {"id": 11, "name": "کیف", "price": 300000, "about": "کیف دستی"}],
    )
    user_payload = seen["messages"][1]["content"]
    assert len(user_payload) < 1500
    assert "phone" not in user_payload and "address" not in user_payload
    assert "123" not in user_payload
    assert "first_name" not in user_payload
    assert answer == "این دو مورد را مقایسه کن."
    assert ids == [10]

def test_parse_budget_text_persian_and_english_amounts():
    assert gift.parse_budget_text("۵۰۰ هزار") == 500_000
    assert gift.parse_budget_text("1.5 میلیون") == 1_500_000
    assert gift.parse_budget_text("500000") == 500_000
    assert gift.parse_budget_text("بودجه نامشخص") is None


def test_product_tags_backup_round_trip_and_old_backup_compatibility(tmp_path):
    source = make_db(tmp_path, "source.db")
    product_id = add_product(source, "عطر")
    tag(source, product_id, "interest", "beauty")

    current = backup.parse(backup.export_bytes(source))
    assert current["tables"]["product_gift_tags"] == [
        {"product_id": product_id, "kind": "interest", "value": "beauty"}
    ]
    restored = make_db(tmp_path, "restored.db")
    backup.restore(restored, current)
    assert restored.all("SELECT product_id,kind,value FROM product_gift_tags")
    assert restored.one("SELECT value FROM product_gift_tags WHERE product_id=?", (product_id,))["value"] == "beauty"

    old_payload = backup.snapshot(source)
    old_payload["tables"].pop("product_gift_tags")
    old = backup.parse(json.dumps(old_payload, ensure_ascii=False).encode("utf-8"))
    assert old["tables"]["product_gift_tags"] == []
    old_restored = make_db(tmp_path, "old-restored.db")
    backup.restore(old_restored, old)
    assert old_restored.one("SELECT COUNT(*) n FROM product_gift_tags")["n"] == 0


def test_product_gift_tags_cascade_on_product_delete(tmp_path):
    db = make_db(tmp_path)
    product_id = add_product(db)
    tag(db, product_id, "interest", "beauty")
    db.execute("DELETE FROM products WHERE id=?", (product_id,))
    assert db.one("SELECT COUNT(*) n FROM product_gift_tags")["n"] == 0


@pytest.fixture

def admin_bot(tmp_path, monkeypatch):
    pytest.importorskip("telebot")
    from telebot import types as telegram_types

    monkeypatch.setenv("BOT_TOKEN", "123:test")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "bot.db"))
    monkeypatch.setenv("ADMIN_IDS", "1")
    sys.modules.pop("shop_bot.main", None)
    module = importlib.import_module("shop_bot.main")
    module.bot.threaded = False
    api = MagicMock()
    for name in ("send_message", "send_photo", "send_document", "answer_callback_query",
                 "edit_message_text", "edit_message_reply_markup", "delete_message",
                 "get_file", "download_file", "copy_message"):
        monkeypatch.setattr(module.bot, name, getattr(api, name))
    module.api = api
    yield module, telegram_types
    sys.modules.pop("shop_bot.main", None)


def admin_call(module, telegram_types, user_id, data):
    call = telegram_types.CallbackQuery.de_json({
        "id": "gift-test", "chat_instance": "x", "data": data,
        "from": {"id": user_id, "is_bot": False, "first_name": "t"},
        "message": {"message_id": 1, "date": 0,
                    "chat": {"id": user_id, "type": "private"}},
    })
    module._admin_callback(call, data.split(":")[2:] if data.startswith("sh:a:") else data.split(":"))


def test_gift_tag_admin_operations_reject_non_admin_and_allow_admin(admin_bot):
    module, telegram_types = admin_bot
    product_id = add_product(module.db, "محصول تست")

    admin_call(module, telegram_types, 999, f"sh:a:giftflip:{product_id}:interest:beauty")
    assert module.db.one("SELECT COUNT(*) n FROM product_gift_tags")["n"] == 0
    admin_call(module, telegram_types, 999, "sh:a:giftuntagged:1")
    assert not module.api.send_message.called

    admin_call(module, telegram_types, 1, f"sh:a:giftflip:{product_id}:interest:beauty")
    assert module.db.one("SELECT value FROM product_gift_tags WHERE product_id=?", (product_id,))["value"] == "beauty"
    admin_call(module, telegram_types, 1, f"sh:a:giftflip:{product_id}:interest:beauty")
    assert module.db.one("SELECT COUNT(*) n FROM product_gift_tags WHERE product_id=?", (product_id,))["n"] == 0


def test_mini_app_gift_options_suggest_validation_and_maintenance(tmp_path, monkeypatch):
    pytest.importorskip("flask")
    from flask import Flask
    import hashlib
    import hmac
    import time
    from urllib.parse import urlencode
    from shop_bot import web

    shop_id, buyer, token = 1, 1001, "111:gift-test-token"
    rows = {shop_id: {"id": shop_id, "token": token, "bot_username": "gift_test_bot"}}
    fake = type(sys)("bot_factory")
    fake.CHILD_ROOT = str(tmp_path)
    fake.PRODUCTS = {"shop": {"db_name": "shop.db"}}
    fake.db_exec = lambda sql, params=(), fetchone=False: rows.get(params[0])
    monkeypatch.setitem(sys.modules, "bot_factory", fake)
    web._RATE.clear()
    web._DB_CACHE.clear()
    store_dir = tmp_path / str(shop_id)
    store_dir.mkdir()
    db = ShopDB(store_dir / "shop.db")
    db.init()
    category_id = db.execute("INSERT INTO categories(title) VALUES('دسته')")
    product_id = add_product(db, "محصول وب", category_id=category_id, price=1000, stock=9)
    tag(db, product_id, "age", "18_30")
    app = Flask(__name__)
    web.register_shop_web(app)
    client = app.test_client()

    def headers():
        data = {"auth_date": str(int(time.time())),
                "user": json.dumps({"id": buyer, "first_name": "t"})}
        check = "\n".join(f"{key}={data[key]}" for key in sorted(data))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return {"Authorization": "tma " + urlencode(data)}

    head = headers()
    options = client.get("/shop/1/api/gift/options", headers=head)
    assert options.status_code == 200
    assert set(options.get_json()["recipients"]) == set(gift.RECIPIENTS)
    assert "budgets" in options.get_json()

    payload = {"recipient": "any", "age": "18_30", "occasion": "none",
               "interests": [], "budget_max": None, "offset": 0}
    result = client.post("/shop/1/api/gift/suggest", json=payload, headers=head)
    assert result.status_code == 200, result.get_json()
    data = result.get_json()
    assert len(data["items"]) <= 5
    assert data["items"][0]["id"] == product_id
    assert data["items"][0]["display_price"] == 1000

    invalid = dict(payload, recipient="girl", age="18_30")
    assert client.post("/shop/1/api/gift/suggest", json=invalid, headers=head).status_code == 400
    invalid = dict(payload, recipient=[])
    assert client.post("/shop/1/api/gift/suggest", json=invalid, headers=head).status_code == 400
    invalid = dict(payload, interests=["beauty", "fashion", "home", "game"])
    assert client.post("/shop/1/api/gift/suggest", json=invalid, headers=head).status_code == 400
    assert client.get("/shop/1/api/gift/options").status_code == 401

    db.set_setting("maintenance", "1")
    assert client.get("/shop/1/api/gift/options", headers=head).status_code == 503
    assert client.post("/shop/1/api/gift/suggest", json=payload, headers=head).status_code == 503
    web._DB_CACHE.clear()


def _ids(result):
    return [item["product_id"] for item in result["items"]]


def test_missing_age_info_does_not_discard_interest(tmp_path):
    db = make_db(tmp_path)
    perfume = add_product(db, "عطر")
    tag(db, perfume, "interest", "beauty")
    add_product(db, "قابلمه")  # newer, so it would win a tie
    result = gift.recommend(db, "any", "18_30", "none", ["beauty"])
    assert _ids(result) == [perfume]
    assert result["relaxed"] == []


def test_matches_still_rank_first_after_relaxing(tmp_path):
    db = make_db(tmp_path)
    perfume = add_product(db, "عطر")
    tag(db, perfume, "interest", "beauty")
    add_product(db, "قابلمه")
    result = gift.recommend(db, "any", "18_30", "birthday", ["beauty"])
    assert result["relaxed"] == ["interest", "occasion"]
    assert _ids(result)[0] == perfume


def test_conflicting_age_is_still_filtered(tmp_path):
    db = make_db(tmp_path)
    older = add_product(db, "عصا")
    tag(db, older, "age", "50_plus")
    plain = add_product(db, "ماگ")
    assert _ids(gift.recommend(db, "any", "18_30", "none")) == [plain]


@pytest.mark.parametrize("recipient,age,other", [
    ("woman", "31_50", "man"), ("man", "31_50", "woman"),
    ("boy", "child", "girl"), ("girl", "child", "boy"),
])
def test_other_recipient_is_never_suggested(tmp_path, recipient, age, other):
    db = make_db(tmp_path)
    wrong = add_product(db, "کالای برچسب‌دار")
    tag(db, wrong, "recipient", other)
    result = gift.recommend(db, recipient, age, "birthday", ["home"])
    assert result["items"] == []
    assert result["relaxed"] == []
    assert _ids(gift.recommend(db, "any", age, "none")) == [wrong]


def test_recipient_from_text_unisex_and_mixed_tags(tmp_path):
    db = make_db(tmp_path)
    add_product(db, "کمربند مردانه")
    both = add_product(db, "ساعت زنانه و مردانه")
    unisex = add_product(db, "ماگ")
    tag(db, unisex, "recipient", "any")
    mixed = add_product(db, "گل سر")
    tag(db, mixed, "recipient", "woman")
    tag(db, mixed, "recipient", "girl")
    assert set(_ids(gift.recommend(db, "woman", "18_30", "none"))) == {both, unisex, mixed}


def test_tags_are_detected_from_title_description_and_category(tmp_path):
    tags = gift.detect_tags({"title": "ادکلن مردانه", "description": "مناسب تولد", "category": "کتابها"})
    assert tags["recipient"] == {"man"}
    assert tags["occasion"] == {"birthday"}
    assert tags["interest"] == {"beauty", "book_art"}


def test_shop_library_can_grow_and_shrink(tmp_path):
    db = make_db(tmp_path)
    pid = add_product(db, "ماگ سرامیکی")
    assert [p["id"] for p in gift.undetected_products(db)] == [pid]
    gift.add_keyword(db, "interest", "home", "ماگ")
    assert gift.product_tags(db, pid)[1]["interest"] == {"home"}
    assert gift.undetected_products(db) == []
    assert gift.recommend(db, "any", "18_30", "none", ["home"])["relaxed"] == []
    gift.remove_keyword(db, "interest", "home", gift.keyword_id("ماگ"))
    assert gift.product_tags(db, pid)[1]["interest"] == set()

    gift.remove_keyword(db, "interest", "beauty", gift.keyword_id("عطر"))
    assert "عطر" not in gift.library(db)["interest"]["beauty"]
    assert "عطر" in gift.library()["interest"]["beauty"]
    gift.add_keyword(db, "interest", "beauty", "عطر")
    assert "عطر" in gift.library(db)["interest"]["beauty"]


def test_manual_tags_override_detection_until_reset(tmp_path):
    db = make_db(tmp_path)
    pid = add_product(db, "عطر مردانه")
    gift.toggle_tag(db, pid, "recipient", "man")  # remove the only detected value
    assert gift.product_tags(db, pid)[1]["recipient"] == set()
    assert [i["product_id"] for i in gift.recommend(db, "woman", "18_30", "none")["items"]] == [pid]
    gift.reset_tags(db, pid)
    assert gift.product_tags(db, pid)[1]["recipient"] == {"man"}


def test_custom_words_survive_backup(tmp_path):
    db = make_db(tmp_path)
    gift.add_keyword(db, "interest", "home", "ماگ")
    data = backup.snapshot(db)
    other = make_db(tmp_path, "other.db")
    backup.restore(other, data)
    assert "ماگ" in gift.library(other)["interest"]["home"]


@pytest.mark.parametrize("title,description,kind,expected", [
    ("کیف قهوه ای", "", "interest", {"fashion"}),
    ("قهوه‌ساز برقی", "", "interest", {"home"}),
    ("ماگ", "با طراحی زیبا", "interest", set()),
    ("گوشی بدون شارژر", "", "interest", set()),
    ("پازل", "مناسب ۳ تا ۷ سال", "age", {"child"}),
    ("یخچال", "۵ سال گارانتی، ۱۰ تا ۱۵ سال ضمانت قطعات", "age", set()),
    ("لگو", "بالای ۵۰ قطعه", "age", set()),
    ("عروسک خرسی", "", "age", {"child"}),
    ("کفش دخترانه", "", "recipient", {"girl", "woman"}),
    ("پیراهن دخترانه", "مناسب ۵ تا ۹ سال", "recipient", {"girl"}),
    ("ریش‌تراش برقی", "", "recipient", {"man"}),
    ("لباس ورزشی", "مناسب آقایان نیست، ویژه بانوان", "recipient", {"woman"}),
])
def test_smarter_detection(title, description, kind, expected):
    assert gift.detect_tags({"title": title, "description": description, "category": ""})[kind] == expected


@pytest.mark.parametrize("text,expected", [
    ("برای مامانم ۵۰ ساله تولد، عاشق کتابه، تا ۵۰۰ هزار",
     {"recipient": "woman", "age": "31_50", "occasion": "birthday", "interests": ["book_art"], "budget_max": 500000}),
    ("کادو برای پسرم ۷ سالشه بازی دوست داره", {"recipient": "boy", "age": "child", "interests": ["game"]}),
    ("برای پدربزرگم", {"recipient": "man", "age": "50_plus"}),
    ("دخترم ۲۵ ساله است، ۲ میلیون", {"recipient": "woman", "age": "18_30", "budget_max": 2000000}),
    ("برای دخترم", {"recipient": "girl", "age": "child"}),
    ("دوست دخترم ۲۲ سالشه", {"recipient": "woman", "age": "18_30"}),
    ("سلام خوبی", {}),
])
def test_parse_request(text, expected):
    assert gift.parse_request(text) == expected


def test_equal_scores_prefer_title_match_and_good_reviews(tmp_path):
    db = make_db(tmp_path)
    by_title = add_product(db, "عطر")
    by_text = add_product(db, "جعبه", "یک عطر هم دارد")
    assert _ids(gift.recommend(db, "any", "18_30", "none", ["beauty"])) == [by_title, by_text]
    db.execute("INSERT INTO users(user_id) VALUES(5)")
    db.execute("INSERT INTO reviews(user_id,product_id,rating) VALUES(5,?,1)", (by_title,))
    assert _ids(gift.recommend(db, "any", "18_30", "none", ["beauty"]))[0] == by_text


@pytest.mark.parametrize("gender,age,expected", [
    ("woman", "child", "girl"), ("woman", "31_50", "woman"), ("man", "teen", "boy"),
    ("man", "50_plus", "man"), ("any", "child", "any"),
])
def test_recipient_from_gender_and_age(gender, age, expected):
    assert gift.recipient_for(gender, age) == expected
