# -*- coding: utf-8 -*-
"""
موتور «لیگ مسابقه»: ثبت‌نام، پرسیدن سؤال‌ها، امتیازدهی بر اساس سرعت و جدول زنده.

این فایل به تلگرام وابسته نیست؛ ارسال/ویرایش پیام از طریق transport انجام می‌شود:
    send(chat_id, text, rows) -> message_id
    edit(chat_id, message_id, text, rows)
    notify(user_id, text)
rows = [[(متن دکمه, callback_data), ...], ...]
"""
import html
import json
import random
import re
import threading
import time
from collections import deque

MAX_POINTS = 100          # پاسخ درستِ فوری
MIN_POINTS = 50           # پاسخ درست در آخرین لحظه
GAP_SECONDS = 6           # مکث بین دو سؤال (برای دیدن پاسخ درست)
EDIT_EVERY = 4.0          # حداقل فاصله‌ی ویرایش جدول زنده (محدودیت تلگرام)
MAX_SEND_FAILS = 5
TEXT_LIMIT = 4000         # سقف تلگرام ۴۰۹۶ (واحد UTF-16)
STREAK_FROM = 3           # از چندمین پاسخ درستِ پشت‌سرهم امتیاز اضافه داده شود
STREAK_BONUS = 20
MIN_PRIZE_PLAYERS = 3     # حداقل شرکت‌کننده‌ی فعال (غیر از میزبان) برای پرداخت جایزه
SQUARES = ("🟦", "🟩")
TOP_SHOWN = 15            # تعداد نفرات جدول در پیام کانال/گروه
HEARTS_SHOWN = 5          # قلب‌های آخرین سؤال‌ها (تا هر نفر یک خط بماند)
SEPARATOR = "· · ┈┈ ✦ ┈┈ · ·"
COLORS = ("🟣", "🔵", "🟢", "🟡", "🟠", "🔴")   # رنگ سرتیتر با هر سؤال عوض می‌شود
AVATARS = ("🦊", "🐼", "🦁", "🐯", "🐨", "🐸", "🐙", "🦉", "🐬", "🦄", "🐝", "🦋", "🐢", "🐳", "🦜",
           "🐺", "🦒", "🐧", "🦔", "🐞", "🦩", "🐲", "🦚", "🐹", "🐰", "🦅", "🐊", "🦈", "🐘", "🦘")
# ویرایشی که با این خطاها رد شود دیگر شدنی نیست؛ پیام تازه فرستاده می‌شود
GONE_ERRORS = ("message to edit not found", "message can't be edited", "message_id_invalid")
BOT_ACCURACY = (0.45, 0.65)   # حریف تمرینی: سطح متوسط
BOT_SPEED = (0.25, 0.9)       # لحظه‌ی پاسخ، نسبت به زمان سؤال
BOT_NAMES = ("دکتر پیپت", "استاد گایتون", "میتوکندری پرتلاش", "نورون بیدار", "آنزیم تندرو",
             "گلبول کنجکاو", "سیناپس سریع", "پروفسور لام", "ریبوزوم خستگی‌ناپذیر", "هیپوکامپ حافظ")
RUNNING = ("asking", "gap", "paused")
ACTIVE = ("reg",) + RUNNING

RED, WHITE = "❤️", "🤍"
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa(x) -> str:
    return str(x).translate(_FA)


def esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def points_for(elapsed: float, limit: float) -> int:
    left = max(0.0, min(1.0, 1 - elapsed / limit))
    return int(round(MIN_POINTS + (MAX_POINTS - MIN_POINTS) * left))


def streak_at(answers: dict, last: int) -> int:
    """تعداد پاسخ‌های درستِ پشت‌سرهم که به سؤال last ختم می‌شود."""
    n = 0
    while last >= 0 and answers.get(str(last), [0])[0] > 0:
        n, last = n + 1, last - 1
    return n


def humans(players: dict) -> list:
    """بازیکنان واقعی؛ آیدی حریف تمرینی منفی است."""
    return [p for uid, p in players.items() if int(uid) > 0]


def _units(s: str) -> int:
    """طول متنی که تلگرام می‌شمارد (بدون تگ‌های HTML)."""
    return len(html.unescape(re.sub(r"<[^>]*>", "", s)).encode("utf-16-le")) // 2


class RetryLater(Exception):
    def __init__(self, seconds: float = 5):
        super().__init__(f"retry after {seconds}s")
        self.seconds = seconds


class League:
    def __init__(self, lid: int, data: dict):
        self.id = lid
        self.d = data
        self.ops = deque()        # ارسال/ویرایش‌های قطعی، به ترتیب
        self.dirty = False        # جدول زنده نیاز به به‌روزرسانی دارد
        self.cooldown = 0.0
        self.last_edit = 0.0
        self.started = 0.0        # لحظه‌ی ارسال سؤال فعلی
        self.gap_until = 0.0
        self.fails = 0
        self.plan = {}            # پاسخ‌های در راهِ حریف‌های تمرینی


class Engine:
    def __init__(self, transport, save, name_of=None, clock=time.monotonic,
                 escrow=None, settle=None, review_url=None, bot_username=""):
        """save(lid, host_id, chat_id, phase, data_json)؛ name_of(uid, fallback) نام نمایشی.
        escrow(lid, host, جایزه, هزینه‌ی راه‌اندازی) -> متن خطا یا ''؛ settle(lid, [(uid, سکه)]) واریز جایزه/برگشت؛
        review_url(lid) -> لینک مرور خصوصی."""
        self.escrow = escrow or (lambda lid, host, total, fee: "")
        self.bot_username = bot_username
        self.settle = settle or (lambda lid, pays: None)
        self.review_url = review_url or (lambda lid: "")
        self.t = transport
        self._save = save
        self.name_of = name_of or (lambda uid, fallback: fallback)
        self.clock = clock
        self.lock = threading.RLock()
        self.leagues = {}

    # ---------- ذخیره ----------
    def persist(self, lg: League):
        d = lg.d
        try:
            self._save(lg.id, d["host"], d["chat_id"], d["phase"], json.dumps(d, ensure_ascii=False))
        except Exception as e:
            print(f"[league] save {lg.id}: {e!r}")

    def restore(self, lid: int, data: dict):
        """بعد از ری‌استارت: مسابقه‌ی در حال اجرا متوقف می‌شود و سؤال ناتمام دوباره پرسیده می‌شود."""
        lg = League(lid, data)
        d = lg.d
        with self.lock:
            self.leagues[lid] = lg
            if d.get("q_msg"):
                d.setdefault("board_msg", d["q_msg"])     # مسابقه‌ی باز از نسخه‌ی قبل
            if d["phase"] in ("asking", "gap"):
                if d["phase"] == "asking":
                    for p in d["players"].values():
                        p["a"].pop(str(d["i"]), None)
                    d["next"] = d["i"]
                    d["closed"] = d["i"]
                    if d.get("q_msg"):
                        old = d["q_msg"]
                        lg.ops.append(("edit", old, lambda: ("⏸ این سؤال دوباره پرسیده می‌شود.", [])))
                        d["q_msg"] = None
                d["phase"] = "paused"
                lg.ops.append(("notify", "⏸ ربات دوباره راه افتاد و مسابقه‌ات متوقف مانده. از /league ادامه بده."))
                self.persist(lg)

    # ---------- پرس‌وجو ----------
    def get(self, lid: int):
        return self.leagues.get(lid)

    def of_host(self, uid: int):
        with self.lock:
            return next((l for l in self.leagues.values() if l.d["host"] == uid and l.d["phase"] in ACTIVE), None)

    def of_chat(self, chat_id: int):
        with self.lock:
            return next((l for l in self.leagues.values() if l.d["chat_id"] == chat_id and l.d["phase"] in ACTIVE), None)

    # ---------- ساخت و ثبت‌نام ----------
    def create(self, lid: int, host: int, host_name: str, chat_id: int, cfg: dict, questions: list) -> League:
        """پیام ثبت‌نام را همان لحظه می‌فرستد؛ خطای ارسال به صداکننده برمی‌گردد."""
        data = {"host": host, "host_name": host_name, "chat_id": chat_id, "cfg": cfg, "qs": questions,
                "phase": "reg", "players": {}, "i": 0, "next": 0, "closed": 0, "join_msg": None, "q_msg": None,
                "pause_after": False}
        # حریف تمرینی فقط در حالت فردی، و همیشه با 🤖 مشخص است
        count = 0 if cfg.get("teams") else min(cfg.get("bots", 0), len(BOT_NAMES))
        for n, nick in enumerate(random.sample(BOT_NAMES, count), 1):
            data["players"][str(-n)] = {"name": f"🤖 {nick}", "a": {},
                                        "skill": random.uniform(*BOT_ACCURACY)}
        lg = League(lid, data)
        data["join_msg"] = self.t.send(chat_id, *self.join_view(lg))
        with self.lock:
            self.leagues[lid] = lg
        self.persist(lg)
        return lg

    def _add_player(self, lg, uid: int, name: str) -> dict:
        key = str(uid)
        p = lg.d["players"].get(key)
        if p is None:
            p = lg.d["players"][key] = {"name": name, "a": {}}
        else:
            p["name"] = name
        return p

    def join(self, lid: int, uid: int, name: str, team=None) -> str:
        with self.lock:
            lg = self.get(lid)
            if not lg or lg.d["phase"] not in ACTIVE:
                return "این مسابقه تمام شده است."
            teams = lg.d["cfg"].get("teams")
            if teams and team not in (0, 1):
                return "تیمت را انتخاب کن (دکمه‌های پیام ثبت‌نام)."
            p = lg.d["players"].get(str(uid))
            if p is not None:
                if not teams or p["team"] == team:
                    return "✅ قبلاً ثبت‌نام کرده‌ای."
                if lg.d["phase"] != "reg":
                    return "بعد از شروع مسابقه نمی‌شود تیم را عوض کرد."
            p = self._add_player(lg, uid, name)
            if teams:
                p["team"] = team
            lg.dirty = True
            self.persist(lg)
            if teams:
                return f"✅ رفتی تیم {SQUARES[team]} {teams[team]}"
            return "✅ اسمت به لیست شرکت‌کننده‌ها اضافه شد."

    # ---------- کنترل میزبان ----------
    def _host_league(self, lid: int, uid: int):
        lg = self.get(lid)
        if not lg or lg.d["host"] != uid or lg.d["phase"] not in ACTIVE:
            return None
        return lg

    def start(self, lid: int, uid: int) -> str:
        with self.lock:
            lg = self._host_league(lid, uid)
            if not lg or lg.d["phase"] != "reg":
                return "الان نمی‌شود شروع کرد."
            if not humans(lg.d["players"]):
                return "هنوز کسی ثبت‌نام نکرده است."
            if lg.d["cfg"].get("teams") and {p["team"] for p in lg.d["players"].values()} != {0, 1}:
                return "هر دو تیم باید حداقل یک عضو داشته باشند."
            total = sum(lg.d["cfg"].get("prizes") or [])
            fee = lg.d["cfg"].get("fee") or 0
            if total or fee:
                error = self.escrow(lg.id, uid, total, fee)
                if error:
                    return error
                lg.d["escrow"] = total
                lg.d["fee_paid"] = fee
            join_msg = lg.d["join_msg"]
            lg.d["phase"] = "gap"
            lg.gap_until = self.clock() + 3
            lg.dirty = False
            lg.ops.append(("edit", join_msg, lambda: self.join_view(lg, started=True)))
            self.persist(lg)
            return "▶️ مسابقه تا چند ثانیه‌ی دیگر شروع می‌شود."

    def pause(self, lid: int, uid: int) -> str:
        with self.lock:
            lg = self._host_league(lid, uid)
            if not lg or lg.d["phase"] not in ("asking", "gap"):
                return "مسابقه در حال اجرا نیست."
            if lg.d["phase"] == "gap":
                lg.d["phase"] = "paused"
                self.persist(lg)
                return "⏸ متوقف شد."
            lg.d["pause_after"] = True
            self.persist(lg)
            return "⏸ بعد از همین سؤال متوقف می‌شود."

    def resume(self, lid: int, uid: int) -> str:
        with self.lock:
            lg = self._host_league(lid, uid)
            if not lg or lg.d["phase"] != "paused":
                if lg and lg.d["pause_after"]:
                    lg.d["pause_after"] = False
                    self.persist(lg)
                    return "▶️ توقف لغو شد."
                return "مسابقه متوقف نیست."
            lg.d["phase"] = "gap"
            lg.d["pause_after"] = False
            lg.gap_until = self.clock() + 2
            lg.fails = 0
            self.persist(lg)
            return "▶️ ادامه می‌دهیم."

    def skip(self, lid: int, uid: int) -> str:
        with self.lock:
            lg = self._host_league(lid, uid)
            if not lg or lg.d["phase"] != "asking" or not lg.d["q_msg"]:
                return "الان سؤالی باز نیست."
            self._close(lg)
            return "⏭ سؤال بسته شد."

    def finish(self, lid: int, uid: int) -> str:
        with self.lock:
            lg = self._host_league(lid, uid)
            if not lg or lg.d["phase"] not in RUNNING:
                return "مسابقه هنوز شروع نشده؛ برای بستنش «لغو» را بزن."
            if lg.d["phase"] == "asking" and lg.d["q_msg"]:
                self._close(lg, last=True)
            else:
                self._finish(lg)
            return "⏹ مسابقه تمام شد و نتیجه اعلام می‌شود."

    def cancel(self, lid: int, uid: int) -> str:
        with self.lock:
            lg = self._host_league(lid, uid)
            if not lg:
                return "مسابقه‌ی فعالی نیست."
            d = lg.d
            # هزینه‌ی راه‌اندازی فقط وقتی برمی‌گردد که هنوز هیچ سؤالی تمام نشده باشد
            fee = 0 if d["closed"] else d.get("fee_paid") or 0
            back = (d.get("escrow") or 0) + fee
            if back:
                self.settle(lg.id, [(d["host"], back)])
                d["escrow"] = d["fee_paid"] = 0
            d["phase"] = "cancelled"
            lg.ops.clear()
            lg.dirty = False
            text = "❌ <b>این مسابقه توسط میزبان لغو شد.</b>"
            for mid in (d["join_msg"], d["q_msg"]):
                if mid:
                    lg.ops.append(("edit", mid, lambda: (text, [])))
            self.persist(lg)
            return "❌ مسابقه لغو شد."

    # ---------- پاسخ ----------
    def answer(self, lid: int, uid: int, name: str, qi: int, choice: int) -> str:
        with self.lock:
            now = self.clock()
            lg = self.get(lid)
            if not lg or lg.d["phase"] != "asking" or lg.d["i"] != qi or not lg.d["q_msg"]:
                return "⌛ زمان این سؤال تمام شده است."
            d = lg.d
            limit = d["cfg"]["secs"]
            elapsed = now - lg.started
            if elapsed > limit:
                return "⌛ زمان این سؤال تمام شده است."
            if d["cfg"].get("teams") and str(uid) not in d["players"]:
                return "اول از دکمه‌های پیام ثبت‌نام تیمت را انتخاب کن."
            p = self._add_player(lg, uid, name)
            if str(qi) in p["a"]:
                return "پاسخ تو برای این سؤال ثبت شده؛ فقط اولین انتخاب حساب است."
            pts, streak, bonus = self._record(lg, p, qi, choice, elapsed)
            self.persist(lg)
            sec = fa(f"{elapsed:.1f}")
            if pts:
                extra = f"\n🔥 {fa(streak)} تا پشت‌سرهم: {fa(bonus)} امتیاز اضافه" if bonus else ""
                return f"{RED} درست! +{fa(pts)} امتیاز ({sec} ثانیه){extra}"
            return f"{WHITE} نادرست؛ این بار امتیازی نگرفتی."

    def _record(self, lg, p: dict, qi: int, choice: int, elapsed: float):
        d = lg.d
        pts = points_for(elapsed, d["cfg"]["secs"]) if choice == d["qs"][qi]["correct"] else 0
        streak = streak_at(p["a"], qi - 1) + 1 if pts else 0
        bonus = STREAK_BONUS if streak >= STREAK_FROM else 0
        p["a"][str(qi)] = [pts + bonus, round(elapsed, 2), choice]
        lg.dirty = True
        return pts + bonus, streak, bonus

    def _plan_bots(self, lg):
        d = lg.d
        q = d["qs"][d["i"]]
        lg.plan = {}
        for uid, p in d["players"].items():
            if int(uid) > 0:
                continue
            wrong = [k for k in range(len(q["options"])) if k != q["correct"]]
            choice = q["correct"] if random.random() < p["skill"] else random.choice(wrong)
            lg.plan[uid] = (random.uniform(*BOT_SPEED) * d["cfg"]["secs"], choice)

    def _play_bots(self, lg, until: float):
        for uid, (at, choice) in list(lg.plan.items()):
            if at <= until:
                self._record(lg, lg.d["players"][uid], lg.d["i"], choice, at)
                del lg.plan[uid]

    # ---------- جدول ----------
    def ranking(self, lg: League) -> list:
        """(uid, نام, امتیاز, تعداد درست, قلب‌ها) مرتب بر اساس امتیاز و بعد سرعت."""
        d = lg.d
        closed = d["closed"]
        out = []
        for order, (uid, p) in enumerate(d["players"].items()):
            ans = p["a"]
            hearts = [RED if ans.get(str(q), [0])[0] else WHITE for q in range(closed)]
            if d["phase"] == "asking" and str(d["i"]) in ans and d["i"] >= closed:
                hearts.append(RED if ans[str(d["i"])][0] else WHITE)
            score = sum(v[0] for v in ans.values())
            right = sum(1 for v in ans.values() if v[0])
            spent = sum(v[1] for v in ans.values() if v[0])
            last = d["i"] if d["phase"] == "asking" and str(d["i"]) in ans else closed - 1
            if streak_at(ans, last) >= STREAK_FROM:
                hearts.append("🔥")
            # حریف تمرینی همیشه بعد از همه‌ی بازیکنان واقعی و بیرون از رتبه‌بندی است
            out.append(((int(uid) < 0, -score, spent, order), int(uid), self.name_of(int(uid), p["name"]), score, right, hearts))
        out.sort(key=lambda r: r[0])
        return [r[1:] for r in out]

    def team_scores(self, lg: League):
        """(امتیاز تیم‌ها، N): جمع N امتیاز برتر هر تیم؛ N = تعداد فعال‌های تیم کوچک‌تر."""
        members = ([], [])
        for p in lg.d["players"].values():
            if p["a"]:
                members[p["team"]].append(sum(v[0] for v in p["a"].values()))
        n = min(len(members[0]), len(members[1]))
        return [sum(sorted(m, reverse=True)[:n]) for m in members], n

    def _teams_text(self, lg: League, final: bool = False) -> str:
        teams = lg.d["cfg"].get("teams")
        if not teams or lg.d["phase"] == "reg":
            return ""
        scores, n = self.team_scores(lg)
        lines = [f"{SQUARES[k]} {esc(teams[k])}: <b>{fa(scores[k])}</b>" for k in (0, 1)]
        if n:
            lines.append(f"(جمع {fa(n)} امتیاز برتر هر تیم)")
        if final:
            if scores[0] == scores[1]:
                lines.append("🤝 <b>دو تیم مساوی شدند</b>")
            else:
                lines.append(f"🏆 <b>برنده: تیم {esc(teams[scores[1] > scores[0]])}</b>")
        return "\n".join(lines) + "\n\n"

    def _board(self, lg: League, budget: int, medals: bool = False) -> str:
        """فقط TOP_SHOWN نفر اول؛ هر نفر در یک نقل‌قول جدا، با ایموجی ثابت خودش."""
        rows = self.ranking(lg)
        if not rows:
            return "هنوز کسی ثبت‌نام نکرده."
        avatars = {uid: AVATARS[n % len(AVATARS)]
                   for n, uid in enumerate(u for u in lg.d["players"] if int(u) > 0)}
        for keep in (HEARTS_SHOWN, 0):
            items = []
            divided = False
            for n, (uid, name, score, right, hearts) in enumerate(rows[:TOP_SHOWN], 1):
                title = ""
                if uid > 0:
                    mark = "🥇🥈🥉"[n - 1] if n <= 3 and score else f"{fa(n)}."
                    mark += " " + avatars[str(uid)]
                else:                          # بدون شماره‌ی رتبه
                    mark = "▫️"
                    if not divided:
                        title, divided = "<i>AI‌های رقیب (خارج از رتبه‌بندی)</i>\n", True
                if lg.d["cfg"].get("teams"):
                    mark += " " + SQUARES[lg.d["players"][str(uid)]["team"]]
                line = f"{mark} <b>{esc(name[:30])}"
                if lg.d["phase"] != "reg":
                    line += f" — {fa(score)}"
                line += "</b>"
                if medals:
                    line += f" ({fa(right)} درست)"
                fire = "🔥" if "🔥" in hearts else ""
                marks = [h for h in hearts if h != "🔥"]
                if keep and marks:
                    line += " " + ("…" if len(marks) > keep else "") + "".join(marks[-keep:])
                # \u200f: نام انگلیسی هم راست‌چین بماند
                items.append(f"{title}<blockquote>\u200f{line}{fire}</blockquote>")
            text = f"\n{SEPARATOR}\n".join(items)
            more = len(rows) - len(items)
            tail = f"\n➕ و {fa(more)} نفر دیگر" if more else ""
            if _units(text + tail) <= budget:
                return text + tail
        while items and _units(f"\n{SEPARATOR}\n".join(items)) > budget - 40:
            items.pop()
        return f"\n{SEPARATOR}\n".join(items) + f"\n➕ و {fa(len(rows) - len(items))} نفر دیگر"

    def _footer(self) -> str:
        if not self.bot_username:
            return ""
        return ("\n\n◈━━━━━ ✦ ━━━━━◈\n"
                "🚀 <b>تو هم بیا مسابقه بده!</b>\n"
                f"🤖 @{esc(self.bot_username)} ✨")

    def _header(self, lg: League) -> str:
        c = lg.d["cfg"]
        extra = ""
        if c.get("teams"):
            extra += f"\n👥 تیمی: {SQUARES[0]} {esc(c['teams'][0])} ⚔️ {SQUARES[1]} {esc(c['teams'][1])}"
        if c.get("prizes"):
            extra += (f"\n🎁 جایزه‌ی سه نفر اول: {'، '.join(fa(x) for x in c['prizes'])} سکه "
                      f"(با حداقل {fa(MIN_PRIZE_PLAYERS)} شرکت‌کننده‌ی فعال غیر از میزبان)")
        return (f"🏟 <b>لیگ مسابقه</b> — میزبان: {esc(lg.d['host_name'])}\n"
                f"📘 درس: {esc(c['subject_name'])}\n"
                f"📑 مبحث: {esc(c['chapter_name'])}\n"
                f"🎚 سختی: {esc(c['diff_name'])}\n"
                f"❓ {fa(len(lg.d['qs']))} سؤال | ⏱ هر سؤال {fa(c['secs'])} ثانیه" + extra)

    def join_view(self, lg: League, started: bool = False, over: bool = False):
        d = lg.d
        teams = d["cfg"].get("teams")
        head = self._header(lg)
        if over:
            head += "\n\n🏁 <b>مسابقه تمام شد.</b>"
        elif started:
            head += "\n\n▶️ <b>مسابقه شروع شد!</b> سؤال‌ها در یک پیام، پایین‌تر به‌روز می‌شوند."
        else:
            head += (f"\n\n{RED} پاسخ درست = {fa(MIN_POINTS)} تا {fa(MAX_POINTS)} امتیاز (سریع‌تر، بیشتر)"
                     f"\n{WHITE} بی‌امتیاز"
                     f"\n🔥 از {fa(STREAK_FROM)}مین جواب درستِ پشت‌سرهم، {fa(STREAK_BONUS)} امتیاز اضافه"
                     f"\n\nبرای شرکت {'تیمت را انتخاب کن' if teams else 'دکمه‌ی زیر را بزن'} 👇")
        real = len(humans(d["players"]))
        robots = len(d["players"]) - real
        note = f" · {fa(robots)} تا 🤖" if robots else ""
        head += f"\n\n👥 <b>شرکت‌کننده‌ها ({fa(len(d['players']))}{note})</b>\n"
        if over or (started and not teams):
            rows = []
        elif teams:
            rows = [[(f"{SQUARES[k]} {teams[k]}", f"lg:t:{lg.id}:{k}") for k in (0, 1)]]
        else:
            rows = [[("✋ شرکت می‌کنم", f"lg:j:{lg.id}")]]
        foot = self._footer()
        return head + self._board(lg, TEXT_LIMIT - _units(head + foot)) + foot, rows

    def question_view(self, lg: League, reveal: bool = False):
        d = lg.d
        i = d["i"]
        q = d["qs"][i]
        total = len(d["qs"])
        color = COLORS[i % len(COLORS)]
        done = round(10 * (i + 1) / total)
        head = f"{color} <b>سؤال {fa(i + 1)} از {fa(total)}</b>"
        if not reveal:
            head += f"  |  ⏱ {fa(d['cfg']['secs'])} ثانیه"
        head += f"\n{'▰' * done}{'▱' * (10 - done)}"
        if reveal:
            head = "✅ <b>حل شد! پاسخ درست مشخص شد</b>\n" + head
        elif i:
            head = "🔄 <b>سؤال تازه — همین پیام به‌روز شد</b> 👇\n" + head
        lines = [head, "", esc(q["text"]), ""]
        for k, opt in enumerate(q["options"]):
            tick = " ✅" if reveal and k == q["correct"] else ""
            lines.append(f"{fa(k + 1)}) {esc(opt)}{tick}")
        text = "\n".join(lines)
        if reveal and q.get("explanation"):
            text += f"\n\n💡 {esc(q['explanation'][:500])}"
        text += f"\n\n📊 <b>{fa(TOP_SHOWN)} نفر برتر</b>\n" + self._teams_text(lg)
        foot = self._footer()
        text += self._board(lg, TEXT_LIMIT - _units(text + foot)) + foot
        rows = []
        if not reveal:
            btn = [(fa(k + 1), f"lg:a:{lg.id}:{i}:{k}") for k in range(len(q["options"]))]
            rows = [btn[:2], btn[2:]]
        return text, rows

    def result_view(self, lg: League):
        head = ("🏁 <b>پایان مسابقه — نتیجه‌ی نهایی</b>\n\n" + self._header(lg) + "\n\n"
                + self._teams_text(lg, final=True))
        note = lg.d.get("prize_note", "")
        url = self.review_url(lg.id)
        rows = [[("📚 مرور غلط‌هام", url)]] if url else []
        foot = self._footer()
        board = self._board(lg, TEXT_LIMIT - _units(head + note + foot), medals=True)
        return head + board + note + foot, rows

    # ---------- گردش کار ----------
    def _close(self, lg: League, last: bool = False):
        d = lg.d
        mid = d["q_msg"]
        self._play_bots(lg, float("inf"))     # اگر سؤال زود بسته شد، حریف‌ها هم پاسخشان ثبت شود
        d["closed"] = d["i"] + 1
        d["next"] = d["i"] + 1
        d["phase"] = "gap"
        lg.dirty = False
        frozen = self.question_view(lg, reveal=True)
        lg.ops.append(("edit", mid, lambda: frozen))
        d["q_msg"] = None
        if last or d["next"] >= len(d["qs"]):
            self._finish(lg)
            return
        if d["pause_after"]:
            d["phase"] = "paused"
            d["pause_after"] = False
            lg.ops.append(("notify", "⏸ مسابقه متوقف شد. از /league ادامه بده."))
        else:
            lg.gap_until = self.clock() + GAP_SECONDS
        self.persist(lg)

    def _finish(self, lg: League):
        d = lg.d
        d["phase"] = "done"
        lg.dirty = False
        self._pay_prizes(lg)
        if d["cfg"].get("teams"):
            lg.ops.append(("edit", d["join_msg"], lambda: self.join_view(lg, over=True)))
        result = self.result_view(lg)
        lg.ops.append(("send", lambda: result))
        lg.ops.append(("notify", result[0]))
        self.persist(lg)

    def _pay_prizes(self, lg: League):
        d = lg.d
        held = d.get("escrow") or 0
        if not held:
            return
        rows = [r for r in self.ranking(lg) if r[0] > 0 and r[0] != d["host"] and d["players"][str(r[0])]["a"]]
        winners = []
        if len(rows) >= MIN_PRIZE_PLAYERS:
            winners = [(r[0], r[1], amount) for r, amount in zip(rows, d["cfg"]["prizes"]) if r[2] > 0 and amount]
        pays = [(uid, amount) for uid, _, amount in winners]
        back = held - sum(a for _, a in pays)
        if back:
            pays.append((d["host"], back))
        try:
            self.settle(lg.id, pays)
        except Exception as e:
            print(f"[league] prize {lg.id}: {e!r}")
            d["prize_note"] = "\n\n⚠️ واریز جایزه ناموفق بود؛ به پشتیبانی پیام بدهید."
            return
        d["escrow"] = 0
        if winners:
            d["prize_note"] = "\n\n🎁 <b>جایزه‌ها</b>\n" + "\n".join(
                f"{esc(name[:30])}: {fa(amount)} سکه" for _, name, amount in winners)
        else:
            d["prize_note"] = "\n\n🎁 شرایط جایزه جور نشد؛ سکه‌ها به میزبان برگشت."

    def tick(self):
        for lg in list(self.leagues.values()):
            try:
                self._tick(lg)
            except Exception as e:
                print(f"[league] tick {lg.id}: {e!r}")

    def _tick(self, lg: League):
        with self.lock:
            now = self.clock()
            d = lg.d
            if d["phase"] == "asking" and d["q_msg"]:
                self._play_bots(lg, now - lg.started)
                qi = str(d["i"])
                real = humans(d["players"])
                everyone = real and all(qi in p["a"] for p in real)
                if everyone or now - lg.started >= d["cfg"]["secs"]:
                    self._close(lg)
            elif d["phase"] == "gap" and now >= lg.gap_until and not lg.ops:
                d["phase"] = "asking"
                d["i"] = d["next"]
                d["q_msg"] = None
                lg.dirty = False
                lg.ops.append(("ask",))
                self.persist(lg)
            if now < lg.cooldown:
                return
            op = lg.ops[0] if lg.ops else None
        if op:
            self._run(lg, op)
            return
        if d["phase"] not in ACTIVE:
            self.leagues.pop(lg.id, None)
            return
        with self.lock:
            if not lg.dirty or now - lg.last_edit < EDIT_EVERY:
                return
            if d["phase"] == "reg":
                mid, view = d["join_msg"], self.join_view(lg)
            elif d["phase"] == "asking" and d["q_msg"]:
                mid, view = d["q_msg"], self.question_view(lg)
            else:
                return
            lg.dirty = False
            lg.last_edit = now
        try:
            self.t.edit(d["chat_id"], mid, *view)
        except RetryLater as e:
            lg.cooldown = now + e.seconds
            lg.dirty = True
        except Exception as e:
            print(f"[league] live edit {lg.id}: {e!r}")

    def _show_question(self, lg: League) -> int:
        """همه‌ی سؤال‌ها در یک پیام: اگر هست ویرایش می‌شود، وگرنه فرستاده می‌شود."""
        d = lg.d
        view = self.question_view(lg)
        mid = d.get("board_msg")
        if mid:
            try:
                self.t.edit(d["chat_id"], mid, *view)
                return mid
            except RetryLater:
                raise
            except Exception as e:
                if not any(x in str(e).lower() for x in GONE_ERRORS):
                    raise
        d["board_msg"] = self.t.send(d["chat_id"], *view)
        return d["board_msg"]

    def _run(self, lg: League, op):
        d = lg.d
        kind = op[0]
        try:
            if kind == "edit":
                self.t.edit(d["chat_id"], op[1], *op[2]())
            elif kind == "send":
                self.t.send(d["chat_id"], *op[1]())
            elif kind == "notify":
                self.t.notify(d["host"], op[1])
            elif kind == "ask":
                if d["phase"] != "asking":
                    pass
                else:
                    mid = self._show_question(lg)
                    with self.lock:
                        if d["phase"] == "cancelled":
                            # لغو درست هنگام ارسال سؤال: دکمه‌های همین پیام هم برداشته شود
                            lg.ops.append(("edit", mid, lambda: ("❌ مسابقه لغو شد.", [])))
                        else:
                            d["q_msg"] = mid
                            lg.started = self.clock()
                            lg.last_edit = lg.started
                            lg.fails = 0
                            self._plan_bots(lg)
                            self.persist(lg)
        except RetryLater as e:
            lg.cooldown = self.clock() + e.seconds
            return
        except Exception as e:
            print(f"[league] {kind} {lg.id}: {e!r}")
            if kind in ("ask", "send"):
                lg.fails += 1
                if lg.fails < MAX_SEND_FAILS:
                    lg.cooldown = self.clock() + 3
                    return
                lg.fails = 0
                if kind == "ask":
                    with self.lock:
                        d["phase"] = "paused"
                        d["next"] = d["i"]
                        d["board_msg"] = None        # ادامه با یک پیام تازه
                        lg.ops.append(("notify", "⚠️ ارسال سؤال ناموفق بود و مسابقه متوقف شد. "
                                                 "دسترسی ربات در کانال را بررسی کن و از /league ادامه بده."))
                        self.persist(lg)
        with self.lock:
            if lg.ops and lg.ops[0] is op:
                lg.ops.popleft()
