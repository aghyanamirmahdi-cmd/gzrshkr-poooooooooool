import json

import combos
import smart_chat as s


def test_every_rule_example():
    with open(combos.PATH, encoding="utf-8") as f:
        rules = json.load(f)["rules"]
    wrong = [(r["example"], r["kind"], s._intent(s.norm(r["example"]), r["example"])) for r in rules]
    wrong = [w for w in wrong if w[1] != w[2]]
    assert not wrong, wrong
    assert all(s.private_reply(r["example"]) for r in rules)


def test_negation_and_distance():
    for text in ["برای امتحان استرس ندارم", "این درس اصلا سخت نیست", "امتحان رو دیدی که چی شد اون روز که من رفتم خونه و استرس"]:
        assert combos.match(s.norm(text), s._clean) is None, text


def test_denied_or_asked_feelings():
    kind = lambda x: s._intent(s.norm(x), x)
    assert kind("استرس ندارم برای امتحان") == "fine"
    assert kind("استرس اکسیداتیو چیه") != "stress"


def test_two_part_messages():
    kinds = lambda x: [k for k, _ in s.parts(x)]
    assert kinds("امتحانم خوب بود ولی خستم") == ["happy", "tired"]
    assert kinds("جزوه فیزیولوژی خیلی سخته و گوشی همش حواسمو پرت میکنه") == ["hardsub", "phone"]
    assert kinds("خستم، امتحان فردا رو هم نخوندم")[0] == "tired"
    assert "\n\n" in s.private_reply("امتحانم خوب بود ولی خستم")
    assert s.private_reply("خستم. هموستاز چیه؟").count("محیط داخلی") == 1
    for one in ["سلام، خوبی؟", "امتحان دارم و استرس دارم", "فیلم دیدم و خوابیدم"]:
        assert not kinds(one), (one, kinds(one))
