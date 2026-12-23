"""پیام تبلیغاتی و لینک‌های هدایت‌شونده."""
from types import SimpleNamespace

import promo
from test_shop_bot_admin import ADMIN, message, press, shop, types  # noqa: F401


def test_every_section_builds_and_parses():
    for key in promo.SECTIONS:
        text, link, _ = promo.build(key, "x_bot")
        assert f'href="{link}"' in text
        assert key == "quiz" or promo.parse_payload(f"/start p_{key}", False) == key
    assert promo.parse_payload("/start p_exam", True) is None


def test_every_style_keeps_link():
    for n in range(len(promo.STYLES)):
        for key in promo.SECTIONS:
            text, link, _ = promo.build(key, "x_bot", "250,000", n)
            assert f'href="{link}"' in text and "250,000" in text
        text = promo.card("<t>", "", [], "https://t.me/x", "go", style=n)
        assert "&lt;t&gt;" in text and 'href="https://t.me/x"' in text


def test_shop_promo_and_deep_links(shop, monkeypatch):
    monkeypatch.setattr(shop.bot, "get_me", lambda: SimpleNamespace(username="s_bot"))
    for key in ("shop", "gift", "p_1"):
        assert shop.shop_promo.build(shop.db, key, "s_bot")
    assert shop.shop_promo.build(shop.db, "p_999", "s_bot") is None
    press(shop, 50, "ad:shop")                      # غیرمدیر چیزی نمی‌گیرد
    assert not shop.api.send_message.called
    press(shop, ADMIN, "ad:shop")
    assert "start=shop" in shop.api.send_message.call_args_list[0].args[1]   # تبلیغ، بعد منوی قالب‌ها
    shop.api.send_message.reset_mock()
    press(shop, ADMIN, "ad:shop:3")
    assert "این رو دیدی" in shop.api.send_message.call_args_list[0].args[1]
    cat = shop.db.one("SELECT id,title FROM categories LIMIT 1")
    if cat:
        shop.bot.process_new_messages([message(50, text=f"/start c_{cat['id']}")])
        assert cat["title"] in shop.api.send_message.call_args.args[1]
