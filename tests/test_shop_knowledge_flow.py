import pytest

from test_shop_bot_flow import ADMIN, buttons, press, say, sent, shop  # noqa: F401


@pytest.mark.parametrize("act", ["autoadd", "autotopic:delivery", "autoteach:x", "autoword", "automean:x:about"])
def test_nothing_can_teach_from_telegram(shop, act):  # noqa: F811
    press(shop, ADMIN, f"sh:a:{act}")
    say(shop, ADMIN, text="نمایشگاه = بله")
    assert not shop.db.get_state(ADMIN)
    for key in ("auto_faq", "auto_topic_delivery", "auto_lexicon"):
        assert not shop.db.setting(key)


def test_panel_has_no_teaching_buttons(shop):  # noqa: F811
    press(shop, ADMIN, "sh:a:auto")
    found = str(buttons(sent(shop, ADMIN)[-1]))
    assert "sh:a:autotoggle" in found
    assert not any(x in found for x in ("autoadd", "autotopic", "autofaq", "autoword"))
