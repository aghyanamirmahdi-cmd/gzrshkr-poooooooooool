"""لیگ مسابقه: موتور با ساعت ساختگی؛ telebot لازم ندارد."""
import pytest

from league_engine import Engine, RetryLater, points_for, RED, WHITE


class Fake:
    def __init__(self):
        self.sent, self.edits, self.notes, self.fail = [], [], [], []

    def send(self, chat, text, rows):
        if self.fail:
            raise self.fail.pop(0)
        self.sent.append((chat, text, rows))
        return len(self.sent)

    def edit(self, chat, mid, text, rows):
        self.edits.append((mid, text, rows))

    def notify(self, uid, text):
        self.notes.append((uid, text))


def make(n=2, nick=None):
    t, clock = Fake(), [0.0]
    e = Engine(t, lambda *a: None, name_of=lambda u, f: (nick or {}).get(u, f), clock=lambda: clock[0])
    qs = [{"text": f"Q{i}", "options": list("abcd"), "correct": 1, "explanation": ""} for i in range(n)]
    cfg = {"secs": 20, "subject_name": "s", "chapter_name": "c", "diff_name": "d"}
    lg = e.create(1, 100, "host", -5, cfg, qs)

    def run(seconds):
        for _ in range(int(seconds * 2)):
            clock[0] += 0.5
            e.tick()
    return e, t, lg, run, clock


def test_points_by_speed():
    assert (points_for(0, 20), points_for(10, 20), points_for(20, 20)) == (100, 75, 50)


def test_full_game():
    e, t, lg, run, clock = make(nick={2: "Nick"})
    assert "کسی" in e.start(1, 100)                      # بدون شرکت‌کننده شروع نمی‌شود
    e.join(1, 1, "Ali"), e.join(1, 2, "Sara")
    run(5)
    assert "Nick" in t.edits[-1][1] and "Sara" not in t.edits[-1][1]
    assert e.start(1, 999) != e.start(1, 100)           # فقط میزبان
    run(5)
    assert "Q0" in t.sent[-1][1] and t.sent[-1][2]
    q_msg = lg.d["q_msg"]
    run(1)
    assert RED in e.answer(1, 1, "Ali", 0, 1)
    assert "اولین" in e.answer(1, 1, "Ali", 0, 0)
    run(5)
    live = [x for x in t.edits if x[0] == q_msg][-1]
    assert RED in live[1] and live[2]
    assert WHITE in e.answer(1, 2, "Sara", 0, 0)         # همه جواب دادند ← زود بسته می‌شود
    run(1)
    final = [x for x in t.edits if x[0] == q_msg][-1]
    assert final[2] == [] and "✅" in final[1]
    assert "تمام" in e.answer(1, 2, "Sara", 0, 1)
    run(8)
    assert "Q1" in t.edits[-1][1] and t.edits[-1][0] == q_msg and len(t.sent) == 2
    run(25)                                              # کسی جواب نداد
    result = t.sent[-1][1]
    assert "نتیجه" in result and result.index("Ali") < result.index("Nick")
    assert RED + WHITE in result and WHITE + WHITE in result
    assert lg.d["phase"] == "done" and t.notes and e.of_host(100) is None
    assert e.get(1) is None


def test_pause_resume_skip_cancel():
    e, t, lg, run, _ = make(3)
    e.join(1, 1, "A"), e.join(1, 2, "B")
    e.start(1, 100), run(4)
    e.pause(1, 100)
    e.skip(1, 100)
    run(30)
    assert lg.d["phase"] == "paused" and len(t.sent) == 2
    e.resume(1, 100), run(4)
    assert "Q1" in t.edits[-1][1] and len(t.sent) == 2
    mid = lg.d["q_msg"]
    e.cancel(1, 100), run(2)
    assert any(x[0] == mid and "لغو" in x[1] and x[2] == [] for x in t.edits)
    sent = len(t.sent)
    run(60)
    assert len(t.sent) == sent


def test_late_answer_and_late_join():
    e, t, lg, run, clock = make()
    e.join(1, 1, "A"), e.start(1, 100), run(4)
    clock[0] += 25
    assert "تمام" in e.answer(1, 1, "A", 0, 1)
    run(10)
    assert RED in e.answer(1, 3, "Late", 1, 1)
    assert "3" in lg.d["players"]


def test_retry_after_and_failures():
    e, t, lg, run, _ = make()
    e.join(1, 1, "A"), e.start(1, 100)
    t.fail = [RetryLater(5)]
    run(5)
    assert len(t.sent) == 1
    run(6)
    assert len(t.sent) == 2
    e.skip(1, 100)
    real = t.edit

    def no_rights(mid, *a):
        raise ValueError("no rights")
    t.edit = lambda chat, mid, text, rows: no_rights(mid)
    run(40)
    t.edit = real
    assert lg.d["phase"] == "paused" and "دسترسی" in t.notes[-1][1]


def test_restore_reasks_open_question():
    e, t, lg, run, _ = make()
    e.join(1, 1, "A"), e.join(1, 2, "B"), e.start(1, 100), run(4)
    e.answer(1, 1, "A", 0, 1)
    saved = lg.d
    e2 = Engine(t, lambda *a: None, clock=lambda: 1000.0)
    e2.restore(1, saved)
    assert saved["phase"] == "paused" and saved["next"] == 0 and "0" not in saved["players"]["1"]["a"]


def test_long_board_fits():
    e, t, lg, run, _ = make(30)
    for i in range(300):
        e.join(1, i + 1, "نام بسیار بلند آزمایشی " + str(i))
    lg.d["closed"] = 30
    lg.d["phase"] = "gap"
    assert len(e.result_view(lg)[0].encode("utf-16-le")) // 2 <= 4096


def custom(cfg_extra, n=4, **engine):
    t, clock = Fake(), [0.0]
    e = Engine(t, lambda *a: None, clock=lambda: clock[0], **engine)
    qs = [{"text": f"Q{i}", "options": list("abcd"), "correct": 1, "explanation": ""} for i in range(n)]
    cfg = dict({"secs": 20, "subject_name": "s", "chapter_name": "c", "diff_name": "d"}, **cfg_extra)
    lg = e.create(1, 100, "host", -5, cfg, qs)

    def run(seconds):
        for _ in range(int(seconds * 2)):
            clock[0] += 0.5
            e.tick()
    return e, t, lg, run


def test_streak_bonus_and_reset():
    e, t, lg, run = custom({}, n=5)
    e.join(1, 1, "A"), e.join(1, 2, "B"), e.start(1, 100), run(4)
    got = []
    for qi, choice in enumerate([1, 1, 1, 0, 1]):
        got.append(e.answer(1, 1, "A", qi, choice))
        e.skip(1, 100), run(10)
    pts = [lg.d["players"]["1"]["a"][str(i)][0] for i in range(5)]
    assert pts[2] - pts[1] == 20 and pts[3] == 0 and pts[4] <= 100 and "🔥" in got[2] and "🔥" not in got[1]


def test_teams():
    e, t, lg, run = custom({"teams": ["X", "Y"]}, n=1)
    assert "تیمت" in e.join(1, 1, "A")
    e.join(1, 1, "A", 0), e.join(1, 2, "B", 0)
    assert "هر دو" in e.start(1, 100)
    e.join(1, 3, "C", 1), e.start(1, 100), run(4)
    assert t.edits[0][2], "دکمه‌ی تیم‌ها برای دیررسیده‌ها می‌ماند"
    assert "عوض" in e.join(1, 1, "A", 1)
    assert "تیمت" in e.answer(1, 9, "Z", 0, 1)
    e.answer(1, 1, "A", 0, 1), e.answer(1, 2, "B", 0, 1), e.answer(1, 3, "C", 0, 1)
    scores, n = e.team_scores(lg)
    assert n == 1 and scores[0] == scores[1] <= 100    # تیم بزرگ‌تر امتیاز اضافه نمی‌گیرد
    run(10)
    assert "مساوی" in t.sent[-1][1] and any(x[0] == 1 and x[2] == [] for x in t.edits)


@pytest.mark.parametrize("players,expected", [
    (3, [(1, 30), (2, 20), (100, 10)]),       # نفر سوم امتیاز نگرفته ← سهمش برمی‌گردد
    (2, [(100, 60)]),                          # کمتر از حداقل ← همه برمی‌گردد
])
def test_prizes(players, expected):
    held, paid = [], []
    e, t, lg, run = custom({"prizes": [30, 20, 10]}, n=1,
                           escrow=lambda lid, host, total, fee: held.append(total) or "",
                           settle=lambda lid, pays: paid.append(pays))
    for u in range(1, players + 1):
        e.join(1, u, f"P{u}")
    e.start(1, 100), run(4)
    for u in range(1, players + 1):
        e.answer(1, u, f"P{u}", 0, 1 if u < 3 else 0)
    run(10)
    assert held == [60] and paid == [expected]
    assert sum(a for _, a in paid[0]) == 60


def test_cancel_refunds_and_no_coins_blocks_start():
    paid = []
    e, t, lg, run = custom({"prizes": [30, 20, 10]}, escrow=lambda *a: "no coins",
                           settle=lambda lid, pays: paid.append(pays))
    e.join(1, 1, "A")
    assert e.start(1, 100) == "no coins" and lg.d["phase"] == "reg"
    e.escrow = lambda *a: ""
    e.start(1, 100), e.cancel(1, 100), e.cancel(1, 100)
    assert paid == [[(100, 60)]]


def test_practice_bots_are_labelled_and_get_nothing():
    paid = []
    e, t, lg, run = custom({"bots": 4, "prizes": [30, 20, 10]}, n=3,
                           settle=lambda lid, pays: paid.append(pays))
    assert "شرکت‌کننده‌ها (۴ · ۴ تا 🤖)" in t.sent[0][1]
    assert "کسی" in e.start(1, 100)                      # فقط با ربات شروع نمی‌شود
    e.join(1, 1, "A"), e.join(1, 2, "B"), e.start(1, 100), run(4)
    for qi in range(3):
        e.answer(1, 1, "A", qi, 0), e.answer(1, 2, "B", qi, 0)
        run(10)
    bots = [p for u, p in lg.d["players"].items() if int(u) < 0]
    assert all(len(p["a"]) == 3 and 0.45 <= p["skill"] <= 0.65 for p in bots)
    assert paid == [[(100, 60)]]                          # ربات‌ها حداقلِ لازم را پر نمی‌کنند
    result = t.sent[-1][1]                                # هر دو آدم صفر گرفته‌اند؛ باز هم بالاترند
    assert [r[0] > 0 for r in e.ranking(lg)] == [True, True] + [False] * 4
    assert result.index("خارج از رتبه‌بندی") < result.index("🤖")


def test_practice_bots_accuracy_is_middle():
    e, t, lg, run = custom({"bots": 10}, n=200)
    right = total = 0
    for i in range(200):
        lg.d["i"] = i
        e._plan_bots(lg), e._play_bots(lg, 999)
    for u, p in lg.d["players"].items():
        right += sum(1 for v in p["a"].values() if v[0]); total += len(p["a"])
    assert 0.45 < right / total < 0.65


def test_top_fifteen_quotes_and_footer():
    e, t, lg, run = custom({}, n=1, bot_username="Game_bot")
    for u in range(1, 21):
        e.join(1, u, f"P{u}<x>")
    e.start(1, 100), run(4)
    text = t.sent[-1][1]
    assert text.count("<blockquote>") == text.count("</blockquote>") == 15
    assert "و ۵ نفر دیگر" in text and "@Game_bot" in text and "P1&lt;x&gt;" in text
    assert "@Game_bot" in t.sent[0][1] and "@Game_bot" in e.result_view(lg)[0]


def test_deleted_question_message_is_resent():
    e, t, lg, run = custom({}, n=3)
    e.join(1, 1, "A"), e.join(1, 2, "B"), e.start(1, 100), run(4)
    e.skip(1, 100), run(1)
    real = t.edit

    def gone(*a):
        raise ValueError("Bad Request: message to edit not found")
    t.edit = gone
    run(8)
    t.edit = real
    assert len(t.sent) == 3 and lg.d["q_msg"] == lg.d["board_msg"] == 3


@pytest.mark.parametrize("finished,refund", [(False, 70), (True, 60)])
def test_launch_fee(finished, refund):
    taken, paid = [], []
    e, t, lg, run = custom({"prizes": [30, 20, 10], "fee": 10}, n=3,
                           escrow=lambda lid, host, total, fee: taken.append((total, fee)) or "",
                           settle=lambda lid, pays: paid.append(pays))
    e.join(1, 1, "A"), e.join(1, 2, "B"), e.start(1, 100), run(4)
    if finished:
        e.skip(1, 100), run(1)
    e.cancel(1, 100)
    assert taken == [(60, 10)] and paid == [[(100, refund)]]
