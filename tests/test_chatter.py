# -*- coding: utf-8 -*-
import chatter
import smart_chat as s


def test_more_topics_are_understood():
    cases = {"یه جوک بگو": "joke", "ساعت چنده": "time", "امروز چندمه": "date", "حالم خیلی بده": "sad",
             "خوابم میاد": "sleepy", "حوصلم سر رفته": "bored", "دوستت دارم": "love", "خیلی خنگی": "insult",
             "فردا امتحان دارم": "luck", "دارم درس میخونم": "studying", "صبح بخیر": "morning",
             "چه خبر": "news", "تمرکز ندارم": "phone", "چطوری درس بخونم": "plan"}
    for text, kind in cases.items():
        assert s._intent(s.norm(text), text) == kind, (text, s._intent(s.norm(text), text))
        assert s.private_reply(text), text


def test_every_topic_has_replies():
    for kind, _, _ in chatter.TOPICS:
        assert chatter.say(kind) and chatter.say(kind, rude=True), kind


def test_follow_up_conversation():
    key = (1, 2)
    assert s.private_reply("چطوری", key=key) in s._R["how"]
    assert s.private_reply("خوبم مرسی", key=key) in chatter._FOLLOW_R["glad"][0]
    s.private_reply("چطوری", key=key)
    assert s.private_reply("خیلی بد", key=key) in chatter._FOLLOW_R["sad_more"][0]
    assert s.private_reply("با دوستم دعوام شد", key=key, rude=True) in chatter._FOLLOW_R["vent"][0]
    s.private_reply("فردا امتحان دارم", key=key)
    assert "فیزیولوژی" in s.private_reply("فیزیولوژی", key=key)


def test_group_follow_up_without_name_and_unknown():
    kw = dict(chat_id=-9, user_id=77)
    assert s.group_reply("سرور چطوری", now=1000.0, **kw)
    assert s.group_reply("خوبم", now=1010.0, **kw)
    assert s.group_reply("خوبم", now=1020.0, **kw) is None              # فقط یک بار
    assert "متوجه نشدم" in s.group_reply("سرور قورباغه بنفش", now=1030.0, **kw)
    assert s.group_reply("این سرور دیشب قطع بود", now=1040.0, **kw) is None


def test_crisis_beats_study_tiredness():
    assert s.crisis_reply("از زندگی خسته شدم")
    assert not s.crisis_reply("از درس خسته شدم")


def test_new_question_is_not_swallowed_by_venting():
    key = (3, 4)
    s.private_reply("حالم خیلی بده", key=key)
    assert "امروز" in s.private_reply("امروز چندمه", key=key)


def test_answers_fit_what_was_said():
    assert s.private_reply("سلام خوبی", key=(8, 8)).startswith("سلام! ")
    assert s.private_reply("خوبم تو چی", key=(8, 8)) in chatter._FOLLOW_R["glad_back"][0]
