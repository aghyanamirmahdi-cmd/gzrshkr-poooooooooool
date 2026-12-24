import bot_core as c


def test_group_tone_switches_texts():
    c.init_db()
    c.add_study_group(-100, "g", 1)
    assert c.group_tone(-100) == "polite"
    c.set_group_tone(-100, "rude")
    assert c.group_tone(-100) == "rude"
    for tone, tiers in (("rude", c.SCOLD_TIERS), ("polite", c.SCOLD_TIERS_POLITE)):
        for streak in (1, 2, 3, 5, 20):
            assert c._build_scold_block(1, "x", streak, {}, tone)
        assert set(tiers) == {1, 2, 3, 6, 99}
    text, kb = c.tone_view(-100)
    assert kb and "tone:g:-100:polite" in str(kb.to_dict())
    c.remove_study_group(-100)


def test_rude_tone_reaches_report_and_reminder(monkeypatch):
    c.init_db()
    c.add_study_group(-101, "g2", 1)
    assert c.build_daily_report_messages("2000-01-01", -101)[0].count("امروز هنوز هیچ‌کس")
    c.set_group_tone(-101, "rude")
    text = c.build_daily_report_messages("2000-01-01", -101)[0]
    assert any(x in text for x in c.RUDE_EMPTY_REPORTS)
    monkeypatch.setattr(c, "user_main_group_id", lambda uid: -101)
    assert c.reminder_text(5) in c.RUDE_REMINDERS
    c.remove_study_group(-101)
