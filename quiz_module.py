import json
import random
import time as time_module
from typing import List, Optional, Dict, Any, Tuple

from telebot import types, TeleBot

# ======================
# کلاس مدیریت کوییز
# ======================
class QuizManager:
    def __init__(
        self,
        bot: TeleBot,
        db_exec,
        set_state,
        get_state,
        clear_state,
        is_admin_func,
        is_allowed_func,
        user_link_func,
        admin_kb_func,
        main_menu_kb_func,
        today_str_func,
        dt_str_func,
        now_func,
        safe_int_func,
        normalize_text_func,
        # در صورت نیاز توابع دیگر
    ):
        self.bot = bot
        self.db_exec = db_exec
        self.set_state = set_state
        self.get_state = get_state
        self.clear_state = clear_state
        self.is_admin = is_admin_func
        self.is_allowed = is_allowed_func
        self.user_link = user_link_func
        self.admin_kb = admin_kb_func
        self.main_menu_kb = main_menu_kb_func
        self.today_str = today_str_func
        self.dt_str = dt_str_func
        self.now = now_func
        self.safe_int = safe_int_func
        self.normalize_text = normalize_text_func

        # ثابت‌ها
        self.QUIZ_PAGE_SIZE = 8
        self.QUIZ_ADMIN_SET_PHRASE = "تنظیم دکتر ناسا"
        self.QUIZ_JSON_TEMPLATE = (
            "[\n"
            '  {"q": "پایتخت ایران کجاست؟", "o": ["اصفهان", "تهران", "شیراز", "مشهد"], "a": 1, "e": "تهران پایتخت ایران است."},\n'
            '  {"q": "۲ + ۲ چند می‌شود؟", "o": ["۳", "۴"], "a": 1}\n'
            "]"
        )

    # ---------- توابع کمکی ----------
    def _quiz_upload_instructions(self) -> str:
        return (
            "📝 <b>افزودن سوال به بانک کوییز</b>\n\n"
            "به یکی از این دو روش می‌تونی سوال (یا چند سوال با هم) اضافه کنی:\n"
            "1️⃣ همین متن JSON زیر رو کپی کن، پر کن و همین‌جا بفرست\n"
            "2️⃣ یا یک فایل <code>.json</code> با همین ساختار آپلود کن\n\n"
            f"<code>{self.QUIZ_JSON_TEMPLATE}</code>\n\n"
            "توضیح فیلدها:\n"
            "• <b>q</b> = متن سوال\n"
            "• <b>o</b> = لیست گزینه‌ها\n"
            "• <b>a</b> = شماره گزینه‌ی درست (شمارش از صفر)\n"
            "• <b>e</b> = توضیح جواب (اختیاری)\n\n"
            "برای افزودن چند سوال با هم، همه را داخل یک آرایه [ ] مثل نمونه بالا بفرست.\n\n"
            "برای لغو: /cancel"
        )

    def _first_present(self, item: Dict, keys: List[str]):
        for k in keys:
            if k in item and item[k] is not None:
                return item[k]
        return None

    def add_quiz_items_from_data(self, data: Any, added_by: int) -> int:
        # همان کد موجود، اما با self.db_exec
        if not isinstance(data, list):
            data = [data]
        added = 0
        for item in data:
            if not isinstance(item, dict):
                continue
            q = str(item.get("q") or item.get("question") or "").strip()
            options = item.get("o") or item.get("options") or []
            explanation = str(item.get("e") or item.get("explanation") or "").strip()
            correct_raw = self._first_present(item, ["a", "answer", "correct_index", "correct"])
            if not q or not isinstance(options, list) or not options:
                continue
            try:
                correct = int(correct_raw) if correct_raw is not None else 0
            except (ValueError, TypeError):
                correct = 0
            self.db_exec(
                """
                INSERT INTO quizzes (question, options, correct_index, explanation, added_by, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (q, json.dumps(options, ensure_ascii=False), correct, explanation, added_by, self.dt_str()),
            )
            added += 1
        return added

    # ---------- توابع مدیریت سوالات (شروع/حذف/لیست) ----------
    def start_quiz_upload_flow(self, message):
        self.set_state(message.from_user.id, "upload_quiz", {})
        self.bot.send_message(message.chat.id, self._quiz_upload_instructions())

    def start_delete_quiz_flow(self, message, uid: Optional[int] = None):
        uid = uid or message.from_user.id
        scoped = not self.is_admin(uid)
        if scoped:
            rows = self.db_exec(
                "SELECT id, question FROM quizzes WHERE added_by=? ORDER BY id DESC LIMIT 30",
                (uid,), fetchall=True,
            ) or []
        else:
            rows = self.db_exec("SELECT id, question FROM quizzes ORDER BY id DESC LIMIT 30", fetchall=True) or []
        if not rows:
            self.bot.send_message(
                message.chat.id,
                "هیچ سوالی برای حذف پیدا نشد.",
                reply_markup=self.admin_kb() if self.is_admin(uid) else None,
            )
            return
        lines = ["🗑 لیست سوالات (۳۰ مورد آخر" + (" - فقط سوالات خودت" if scoped else "") + "):\n"]
        for r in rows:
            q_preview = (r["question"] or "")[:40]
            lines.append(f"#{r['id']} — {q_preview}")
        lines.append("\nآیدی عددی سوالی که می‌خواهی حذف کنی را بفرست.\n\nبرای لغو: /cancel")
        self.set_state(uid, "delete_quiz_pick", {})
        self.bot.send_message(message.chat.id, "\n".join(lines))

    def show_quiz_list(self, message, uid: Optional[int] = None):
        uid = uid or message.from_user.id
        if self.is_admin(uid):
            rows = self.db_exec("SELECT id, question, added_by FROM quizzes ORDER BY id DESC LIMIT 50", fetchall=True) or []
            scope_note = "همه‌ی بانک سوالات (۵۰ مورد آخر)"
        else:
            rows = self.db_exec(
                "SELECT id, question, added_by FROM quizzes WHERE added_by=? ORDER BY id DESC LIMIT 50",
                (uid,), fetchall=True,
            ) or []
            scope_note = "سوالاتی که خودت اضافه کردی (۵۰ مورد آخر)"
        if not rows:
            self.bot.send_message(message.chat.id, "هیچ سوالی پیدا نشد.")
            return
        lines = [f"📚 {scope_note}:\n"]
        for r in rows:
            preview = (r["question"] or "")[:40]
            owner = f" | ثبت‌کننده: {r['added_by']}" if self.is_admin(uid) else ""
            lines.append(f"#{r['id']} — {preview}{owner}")
        lines.append("\nبرای حذف یک سوال: /delquiz")
        self.bot.send_message(message.chat.id, "\n".join(lines))

    # ---------- توابع دستیاران کوییز ----------
    def is_quiz_admin(self, chat_id: int, user_id: int) -> bool:
        if self.is_admin(user_id):
            return True
        row = self.db_exec("SELECT 1 FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True)
        return row is not None

    def is_quiz_admin_anywhere(self, user_id: int) -> bool:
        if self.is_admin(user_id):
            return True
        row = self.db_exec("SELECT 1 FROM quiz_admins WHERE user_id=? LIMIT 1", (user_id,), fetchone=True)
        return row is not None

    def add_quiz_admin(self, chat_id: int, user_id: int, added_by: int):
        self.db_exec(
            """
            INSERT INTO quiz_admins (chat_id, user_id, added_by, added_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET added_by=excluded.added_by, added_at=excluded.added_at
            """,
            (chat_id, user_id, added_by, self.dt_str()),
        )

    def remove_quiz_admin(self, chat_id: int, user_id: int):
        self.db_exec("DELETE FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id))

    def can_use_quiz(self, chat_id: int, user_id: int) -> bool:
        return self.is_admin(user_id) or self.is_quiz_admin(chat_id, user_id)

    # ---------- توابع اعضای گروه ----------
    def track_group_member(self, chat_id: int, user):
        # همان کد موجود
        if user is None or getattr(user, "is_bot", False):
            return
        self.db_exec(
            """
            INSERT INTO group_members (chat_id, user_id, first_name, username, last_seen)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, user_id) DO UPDATE SET
                first_name=excluded.first_name,
                username=excluded.username,
                last_seen=excluded.last_seen
            """,
            (chat_id, user.id, getattr(user, "first_name", "") or "", getattr(user, "username", "") or "", self.dt_str()),
        )

    def get_group_member_ids(self, chat_id: int) -> List[int]:
        rows = self.db_exec("SELECT user_id FROM group_members WHERE chat_id=?", (chat_id,), fetchall=True) or []
        return [int(r["user_id"]) for r in rows]

    def get_group_members_page(self, chat_id: int, page: int, page_size: int = 8):
        total = self.db_exec("SELECT COUNT(*) AS c FROM group_members WHERE chat_id=?", (chat_id,), fetchone=True)["c"]
        rows = self.db_exec(
            "SELECT * FROM group_members WHERE chat_id=? ORDER BY first_name ASC LIMIT ? OFFSET ?",
            (chat_id, page_size, page * page_size), fetchall=True,
        ) or []
        return rows, total

    def register_group(self, chat_id: int, chat_title: str, added_by: int):
        self.db_exec(
            """
            INSERT INTO managed_groups (chat_id, chat_title, added_by, added_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET chat_title=excluded.chat_title
            """,
            (chat_id, chat_title, added_by, self.dt_str()),
        )

    # ---------- سشن کوییز ----------
    def pick_question_for_user(self, session_id: int, user_id: int):
        # همان کد، با self.db_exec
        row = self.db_exec(
            """
            SELECT * FROM quizzes
            WHERE id NOT IN (
                SELECT question_id FROM quiz_round_assignments
                WHERE session_id=? AND user_id=?
            )
            ORDER BY RANDOM() LIMIT 1
            """,
            (session_id, user_id), fetchone=True,
        )
        if not row:
            row = self.db_exec("SELECT * FROM quizzes ORDER BY RANDOM() LIMIT 1", fetchone=True)
        return row

    def start_quiz_round(self, session_id: int):
        session = self.db_exec("SELECT * FROM quiz_sessions WHERE id=?", (session_id,), fetchone=True)
        if not session or session["status"] != "active":
            return
        round_num = int(session["current_round"]) + 1
        total_rounds = int(session["total_rounds"])
        if round_num > total_rounds:
            self.finalize_quiz_session(session_id)
            return
        self.db_exec("UPDATE quiz_sessions SET current_round=? WHERE id=?", (round_num, session_id))
        chat_id = int(session["chat_id"])
        users = self.db_exec("SELECT * FROM quiz_session_users WHERE session_id=?", (session_id,), fetchall=True) or []
        if not users:
            self.finalize_quiz_session(session_id)
            return
        for u in users:
            uid = int(u["user_id"])
            name = u["first_name"] or u["username"] or str(uid)
            q = self.pick_question_for_user(session_id, uid)
            if not q:
                continue
            options = json.loads(q["options"])
            kb = types.InlineKeyboardMarkup(row_width=1)
            for i, opt in enumerate(options):
                kb.add(types.InlineKeyboardButton(opt, callback_data=f"qzans:{session_id}:{round_num}:{uid}:{i}"))
            text = (
                f"🎯 سوال دور <b>{round_num}/{total_rounds}</b> برای {self.user_link(uid, name)}:\n\n{q['question']}"
            )
            try:
                sent = self.bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")
                self.db_exec(
                    """
                    INSERT INTO quiz_round_assignments
                    (session_id, round_num, user_id, question_id, chat_id, message_id, answered)
                    VALUES (?, ?, ?, ?, ?, ?, 0)
                    """,
                    (session_id, round_num, uid, q["id"], chat_id, sent.message_id),
                )
            except Exception as e:
                print(f"خطا در ارسال سوال کوییز: {e}")

    def finalize_quiz_session(self, session_id: int):
        session = self.db_exec("SELECT * FROM quiz_sessions WHERE id=?", (session_id,), fetchone=True)
        if not session:
            return
        self.db_exec("UPDATE quiz_sessions SET status='finished' WHERE id=?", (session_id,))
        chat_id = int(session["chat_id"])
        users = self.db_exec("SELECT * FROM quiz_session_users WHERE session_id=?", (session_id,), fetchall=True) or []
        lines = ["🏁 <b>کوییز تمام شد!</b>\n\nنتیجه هرکس:\n"]
        for u in users:
            uid = int(u["user_id"])
            name = u["first_name"] or u["username"] or str(uid)
            stats = self.db_exec(
                """
                SELECT
                  SUM(CASE WHEN answered=1 AND correct=1 THEN 1 ELSE 0 END) AS c,
                  SUM(CASE WHEN answered=1 AND correct=0 THEN 1 ELSE 0 END) AS w,
                  SUM(CASE WHEN answered=0 THEN 1 ELSE 0 END) AS u,
                  COUNT(*) AS total
                FROM quiz_round_assignments WHERE session_id=? AND user_id=?
                """,
                (session_id, uid), fetchone=True,
            )
            c = int(stats["c"] or 0)
            w = int(stats["w"] or 0)
            unanswered = int(stats["u"] or 0)
            total = int(stats["total"] or 0)
            lines.append(f"👤 {self.user_link(uid, name)}: ✅ {c} درست | ❌ {w} غلط" + (f" | ⏳ {unanswered} بی‌پاسخ" if unanswered else "") + f" (از {total})")
            self.db_exec(
                "INSERT INTO user_quiz_history (user_id, session_id, chat_id, correct_count, wrong_count, total, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (uid, session_id, chat_id, c, w, total, self.dt_str()),
            )
        try:
            self.bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML")
        except Exception as e:
            print(f"خطا در ارسال نتیجه کوییز: {e}")

    def maybe_advance_round(self, session_id: int, round_num: int):
        remaining = self.db_exec(
            "SELECT COUNT(*) AS c FROM quiz_round_assignments WHERE session_id=? AND round_num=? AND answered=0",
            (session_id, round_num), fetchone=True,
        )["c"]
        if remaining == 0:
            self.start_quiz_round(session_id)

    def launch_quiz_session(self, chat_id: int, created_by: int, count: int, user_ids: List[int]):
        self.db_exec(
            "INSERT INTO quiz_sessions (chat_id, created_by, total_rounds, current_round, status, created_at) VALUES (?, ?, ?, 0, 'active', ?)",
            (chat_id, created_by, count, self.dt_str()),
        )
        session_id = self.db_exec("SELECT last_insert_rowid() AS id", fetchone=True)["id"]
        names = []
        for uid in user_ids:
            member = self.db_exec("SELECT * FROM group_members WHERE chat_id=? AND user_id=?", (chat_id, uid), fetchone=True)
            name = (member["first_name"] if member else "") or ""
            username = member["username"] if member else ""
            self.db_exec(
                "INSERT OR IGNORE INTO quiz_session_users (session_id, user_id, first_name, username) VALUES (?, ?, ?, ?)",
                (session_id, uid, name, username),
            )
            names.append(self.user_link(uid, name or str(uid)))
        try:
            self.bot.send_message(
                chat_id,
                f"🎯 کوییز شروع شد!\nهر نفر <b>{count}</b> سوال جواب می‌دهد.\nشرکت‌کنندگان:\n" + "\n".join(names),
                parse_mode="HTML",
            )
        except Exception:
            pass
        self.start_quiz_round(session_id)

    # ---------- کیبوردهای کوییز ----------
    def quiz_mode_kb(self, count: int):
        kb = types.InlineKeyboardMarkup()
        kb.add(
            types.InlineKeyboardButton("🎲 رندوم", callback_data=f"qzmode:random:{count}"),
            types.InlineKeyboardButton("✋ انتخاب دستی", callback_data=f"qzmode:manual:{count}:0"),
        )
        return kb

    def quiz_manual_select_kb(self, chat_id: int, count: int, page: int, selected: List[int]):
        rows, total = self.get_group_members_page(chat_id, page, self.QUIZ_PAGE_SIZE)
        kb = types.InlineKeyboardMarkup(row_width=1)
        for r in rows:
            uid = int(r["user_id"])
            label = r["first_name"] or r["username"] or str(uid)
            mark = "✅ " if uid in selected else "▫️ "
            kb.add(types.InlineKeyboardButton(mark + label, callback_data=f"qzsel:{count}:{page}:{uid}"))
        nav = []
        if page > 0:
            nav.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"qzpage:{count}:{page-1}"))
        if (page + 1) * self.QUIZ_PAGE_SIZE < total:
            nav.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"qzpage:{count}:{page+1}"))
        if nav:
            kb.row(*nav)
        if selected:
            kb.add(types.InlineKeyboardButton(f"✅ تایید نهایی ({len(selected)} نفر)", callback_data=f"qzconfirm:{count}"))
        return kb

    # ---------- هندلرهای دستورات ----------
    def cmd_add_quiz(self, message):
        uid = message.from_user.id
        if not self.is_quiz_admin_anywhere(uid):
            self.bot.reply_to(message, "دسترسی نداری.")
            return
        if message.chat.type in ("group", "supergroup"):
            self.bot.reply_to(message, "برای افزودن سوال، این دستور رو در چت خصوصی با ربات بزن.")
            return
        self.start_quiz_upload_flow(message)

    def cmd_quiz_list(self, message):
        uid = message.from_user.id
        if not self.is_quiz_admin_anywhere(uid):
            self.bot.reply_to(message, "دسترسی نداری.")
            return
        if message.chat.type in ("group", "supergroup"):
            self.bot.reply_to(message, "این دستور رو در چت خصوصی با ربات بزن.")
            return
        self.show_quiz_list(message, uid)

    def cmd_del_quiz(self, message):
        uid = message.from_user.id
        if not self.is_quiz_admin_anywhere(uid):
            self.bot.reply_to(message, "دسترسی نداری.")
            return
        if message.chat.type in ("group", "supergroup"):
            self.bot.reply_to(message, "این دستور رو در چت خصوصی با ربات بزن.")
            return
        self.start_delete_quiz_flow(message, uid)

    def cmd_quiz_setup(self, message):
        if not self.can_use_quiz(message.chat.id, message.from_user.id):
            self.bot.reply_to(message, "فقط ادمین ربات یا دستیاران کوییز این گروه می‌توانند کوییز شروع کنند.")
            return
        self.register_group(message.chat.id, message.chat.title or "", message.from_user.id)
        total_q = self.db_exec("SELECT COUNT(*) AS c FROM quizzes", fetchone=True)["c"]
        if not total_q:
            self.bot.reply_to(message, "هنوز هیچ سوالی در بانک سوالات نیست. با /addquiz در چت خصوصی با ربات سوال اضافه کن.")
            return
        self.set_state(message.from_user.id, "quiz_setup_count", {"chat_id": message.chat.id})
        self.bot.reply_to(message, "چند سوال برای هر نفر بپرسم؟ یک عدد بفرست. مثال: 3")

    def cmd_quiz_random_shortcut(self, message):
        if not self.can_use_quiz(message.chat.id, message.from_user.id):
            self.bot.reply_to(message, "دسترسی نداری.")
            return
        args = message.text.split()
        if len(args) != 3 or not args[1].isdigit() or not args[2].isdigit():
            self.bot.reply_to(message, "استفاده: /quizrandom <تعداد سوال هرنفر> <تعداد افراد>")
            return
        count, n = int(args[1]), int(args[2])
        member_ids = self.get_group_member_ids(message.chat.id)
        if not member_ids:
            self.bot.reply_to(message, "هنوز عضوی از گروه شناسایی نشده (باید حداقل یک پیام در گروه بدهند).")
            return
        n = min(n, len(member_ids))
        chosen = random.sample(member_ids, n)
        self.launch_quiz_session(message.chat.id, message.from_user.id, count, chosen)

    def cmd_set_quiz_admin(self, message):
        # فقط ادمین اصلی می‌تواند تنظیم کند
        if not self.is_admin(message.from_user.id):
            self.bot.reply_to(message, "فقط ادمین اصلی ربات می‌تواند دستیار کوییز تعیین کند.")
            return
        if not message.reply_to_message:
            self.bot.reply_to(message, "روی پیام کاربر موردنظر ریپلای کن و دوباره /setquizadmin بزن.")
            return
        target = message.reply_to_message.from_user
        if target.is_bot:
            self.bot.reply_to(message, "نمی‌شود بات را دستیار کوییز کرد.")
            return
        self.track_group_member(message.chat.id, target)
        if self.is_quiz_admin(message.chat.id, target.id):
            self.remove_quiz_admin(message.chat.id, target.id)
            self.bot.reply_to(message, f"❌ {self.user_link(target.id, target.first_name)} از دستیاران کوییز حذف شد.", parse_mode="HTML")
        else:
            self.add_quiz_admin(message.chat.id, target.id, message.from_user.id)
            self.bot.reply_to(
                message,
                f"✅ {self.user_link(target.id, target.first_name)} حالا می‌تواند دستورات کوییز (/quiz) را در این گروه اجرا کند.",
                parse_mode="HTML",
            )

    # ---------- کالبک‌های کوییز ----------
    def cb_quiz_answer(self, call):
        try:
            _, session_id_s, round_num_s, user_id_s, choice_s = call.data.split(":")
            session_id, round_num, target_user_id, choice = int(session_id_s), int(round_num_s), int(user_id_s), int(choice_s)
        except Exception:
            return
        if call.from_user.id != target_user_id:
            self.bot.answer_callback_query(call.id, "این سوال برای شما نیست ❌", show_alert=True)
            return
        assignment = self.db_exec(
            "SELECT * FROM quiz_round_assignments WHERE session_id=? AND round_num=? AND user_id=? AND answered=0",
            (session_id, round_num, target_user_id), fetchone=True,
        )
        if not assignment:
            self.bot.answer_callback_query(call.id, "این سوال قبلاً پاسخ داده شده.", show_alert=True)
            return
        q = self.db_exec("SELECT * FROM quizzes WHERE id=?", (assignment["question_id"],), fetchone=True)
        if not q:
            self.bot.answer_callback_query(call.id, "سوال پیدا نشد.", show_alert=True)
            return
        correct_index = int(q["correct_index"])
        is_correct = 1 if choice == correct_index else 0
        self.db_exec(
            "UPDATE quiz_round_assignments SET answered=1, chosen_index=?, correct=?, answered_at=? WHERE id=?",
            (choice, is_correct, self.dt_str(), assignment["id"]),
        )
        session_user = self.db_exec(
            "SELECT * FROM quiz_session_users WHERE session_id=? AND user_id=?",
            (session_id, target_user_id), fetchone=True,
        )
        name = (session_user["first_name"] if session_user else "") or call.from_user.first_name or str(target_user_id)
        options = json.loads(q["options"])
        explanation = q["explanation"] or "توضیحی ثبت نشده."
        result_text = "✅ درست گفتی!" if is_correct else f"❌ اشتباه! جواب درست: {options[correct_index]}"
        try:
            self.bot.edit_message_text(
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                text=(
                    f"{call.message.html_text if hasattr(call.message, 'html_text') else call.message.text}\n\n"
                    f"{result_text}\n\n💡 {explanation}\n\n🙋 این سوال برای: {self.user_link(target_user_id, name)} بود."
                ),
                reply_markup=None,
                parse_mode="HTML",
            )
        except Exception:
            pass
        self.bot.answer_callback_query(call.id, "ثبت شد ✅")
        self.maybe_advance_round(session_id, round_num)

    def cb_quiz_mode(self, call):
        if not self.can_use_quiz(call.message.chat.id, call.from_user.id):
            self.bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
            return
        parts = call.data.split(":")
        mode = parts[1]
        count = int(parts[2])
        chat_id = call.message.chat.id
        if mode == "random":
            self.set_state(call.from_user.id, "quiz_random_n", {"chat_id": chat_id, "count": count})
            self.bot.edit_message_text(
                "چند نفر رندوم شرکت کنند؟ عدد بفرست.", chat_id=chat_id, message_id=call.message.message_id
            )
            self.bot.answer_callback_query(call.id)
            return
        if mode == "manual":
            page = int(parts[3]) if len(parts) > 3 else 0
            kb = self.quiz_manual_select_kb(chat_id, count, page, [])
            self.bot.edit_message_text(
                "افراد موردنظر را انتخاب کن (چند نفر می‌توانی بزنی):",
                chat_id=chat_id, message_id=call.message.message_id, reply_markup=kb,
            )
            self.bot.answer_callback_query(call.id)

    def cb_quiz_page(self, call):
        _, count_s, page_s = call.data.split(":")
        count, page = int(count_s), int(page_s)
        chat_id = call.message.chat.id
        if not self.can_use_quiz(chat_id, call.from_user.id):
            self.bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
            return
        selected = []
        if call.message.reply_markup:
            for row in call.message.reply_markup.keyboard:
                for btn in row:
                    if btn.text.startswith("✅ ") and btn.callback_data and btn.callback_data.startswith("qzsel:"):
                        selected.append(int(btn.callback_data.split(":")[3]))
        kb = self.quiz_manual_select_kb(chat_id, count, page, selected)
        try:
            self.bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=kb)
        except Exception:
            pass
        self.bot.answer_callback_query(call.id)

    def cb_quiz_select(self, call):
        _, count_s, page_s, uid_s = call.data.split(":")
        count, page, uid = int(count_s), int(page_s), int(uid_s)
        chat_id = call.message.chat.id
        if not self.can_use_quiz(chat_id, call.from_user.id):
            self.bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
            return
        selected = set()
        if call.message.reply_markup:
            for row in call.message.reply_markup.keyboard:
                for btn in row:
                    if btn.text.startswith("✅ ") and btn.callback_data and btn.callback_data.startswith("qzsel:"):
                        selected.add(int(btn.callback_data.split(":")[3]))
        if uid in selected:
            selected.discard(uid)
        else:
            selected.add(uid)
        kb = self.quiz_manual_select_kb(chat_id, count, page, list(selected))
        try:
            self.bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=kb)
        except Exception:
            pass
        self.bot.answer_callback_query(call.id)

    def cb_quiz_confirm(self, call):
        count = int(call.data.split(":")[1])
        chat_id = call.message.chat.id
        if not self.can_use_quiz(chat_id, call.from_user.id):
            self.bot.answer_callback_query(call.id, "دسترسی نداری.", show_alert=True)
            return
        selected = []
        if call.message.reply_markup:
            for row in call.message.reply_markup.keyboard:
                for btn in row:
                    if btn.text.startswith("✅ ") and btn.callback_data and btn.callback_data.startswith("qzsel:"):
                        selected.append(int(btn.callback_data.split(":")[3]))
        if not selected:
            self.bot.answer_callback_query(call.id, "حداقل یک نفر را انتخاب کن.", show_alert=True)
            return
        try:
            self.bot.edit_message_text("✅ لیست نهایی شد، در حال شروع کوییز...", chat_id=chat_id, message_id=call.message.message_id)
        except Exception:
            pass
        self.bot.answer_callback_query(call.id)
        self.launch_quiz_session(chat_id, call.from_user.id, count, selected)

    # ---------- تابع پردازش متن در گروه (برای wizard) ----------
    def try_handle_quiz_group_text(self, message) -> bool:
        """در گروه فقط برای گام عددیِ ویزارد کوییز استفاده می‌شود."""
        uid = message.from_user.id
        st = self.get_state(uid)
        if not st or st["state"] != "quiz_setup_count":
            return False
        data = st["data"] or {}
        if int(data.get("chat_id", 0)) != message.chat.id:
            return False
        if not self.can_use_quiz(message.chat.id, uid):
            return False
        count = self.safe_int(self.normalize_text(message.text or ""), None)
        if count is None or count <= 0:
            self.bot.reply_to(message, "یک عدد معتبر بزرگ‌تر از صفر بفرست.")
            return True
        self.clear_state(uid)
        self.bot.reply_to(message, f"باشه، هر نفر <b>{count}</b> سوال جواب می‌دهد.\nحالا افراد را چطور انتخاب کنم؟", reply_markup=self.quiz_mode_kb(count))
        return True

    # ---------- تابع پردازش وضعیت‌های مربوط به آپلود/حذف سوال در چت خصوصی ----------
    def handle_quiz_admin_only_state(self, message) -> bool:
        """گیت جداگانه برای دستیاران کوییزی که در لیست کاربران مجاز عمومی نیستند."""
        uid = message.from_user.id
        if self.is_allowed(uid):
            return False  # کاربران مجاز از مسیر عادی access_gate رد می‌شوند
        st = self.get_state(uid)
        if not st or st["state"] not in ("upload_quiz", "delete_quiz_pick"):
            return False
        if not self.is_quiz_admin_anywhere(uid):
            return False
        return self._handle_quiz_state_actions(message, st)

    def _handle_quiz_state_actions(self, message, st):
        """پردازش stateهای upload_quiz و delete_quiz_pick"""
        uid = message.from_user.id
        state = st["state"]
        text = self.normalize_text(message.text or "")
        if text == "/cancel":
            self.clear_state(uid)
            self.bot.send_message(message.chat.id, "لغو شد.")
            return True

        if state == "upload_quiz":
            if not self.is_quiz_admin_anywhere(uid):
                return False
            if text.startswith("/"):
                return False
            cleaned = text.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`").strip()
                if cleaned.lower().startswith("json"):
                    cleaned = cleaned[4:].strip()
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError:
                self.bot.reply_to(message, "❌ این متن JSON معتبر نیست.\n\n" + self._quiz_upload_instructions())
                return True
            added = self.add_quiz_items_from_data(data, uid)
            self.clear_state(uid)
            if added:
                msg = f"✅ {added} سوال با موفقیت اضافه شد.\n\nبرای دیدن/مدیریت سوالات خودت: /quizlist"
            else:
                msg = "⚠️ هیچ سوال معتبری در متن پیدا نشد.\n\n" + self._quiz_upload_instructions()
            self.bot.send_message(message.chat.id, msg, reply_markup=self.admin_kb() if self.is_admin(uid) else None)
            return True

        if state == "delete_quiz_pick":
            if not self.is_quiz_admin_anywhere(uid):
                return False
            qid = self.safe_int(text, None)
            if qid is None or qid <= 0:
                self.bot.reply_to(message, "آیدی عددی معتبر بفرست.")
                return True
            row = self.db_exec("SELECT id, added_by FROM quizzes WHERE id=?", (qid,), fetchone=True)
            if not row:
                self.bot.reply_to(message, "سوالی با این آیدی پیدا نشد.")
                self.clear_state(uid)
                return True
            if not self.is_admin(uid) and int(row["added_by"] or 0) != uid:
                self.bot.reply_to(message, "❌ این سوال مال تو نیست؛ فقط می‌توانی سوالاتی که خودت اضافه کردی را حذف کنی.")
                self.clear_state(uid)
                return True
            self.db_exec("DELETE FROM quizzes WHERE id=?", (qid,))
            self.clear_state(uid)
            self.bot.send_message(message.chat.id, f"✅ سوال #{qid} حذف شد.", reply_markup=self.admin_kb() if self.is_admin(uid) else None)
            return True

        return False

    # ---------- تابع پردازش داکیومنت برای آپلود JSON کوییز ----------
    def handle_quiz_document(self, message) -> bool:
        """برگرداندن True اگر فایل مربوط به کوییز پردازش شد."""
        uid = message.from_user.id
        st = self.get_state(uid)
        if not st or st["state"] != "upload_quiz":
            return False
        if not self.is_quiz_admin_anywhere(uid):
            return False
        doc = message.document
        file_name = (doc.file_name or "").lower()
        if not file_name.endswith(".json"):
            self.bot.reply_to(message, "❌ فقط فایل JSON مجاز است.\n\n" + self._quiz_upload_instructions())
            return True
        try:
            file_info = self.bot.get_file(doc.file_id)
            downloaded = self.bot.download_file(file_info.file_path)
            data = json.loads(downloaded.decode("utf-8"))
            added = self.add_quiz_items_from_data(data, uid)
            self.clear_state(uid)
            if added:
                self.bot.send_message(
                    message.chat.id,
                    f"✅ {added} سوال با موفقیت اضافه شد.\n\nحالا می‌توانید در گروه با /quiz استفاده کنید.\nبرای دیدن/مدیریت سوالات خودت: /quizlist",
                    reply_markup=self.admin_kb() if self.is_admin(uid) else None,
                )
            else:
                self.bot.send_message(message.chat.id, "⚠️ هیچ سوال معتبری در فایل پیدا نشد.\n\n" + self._quiz_upload_instructions())
        except json.JSONDecodeError as e:
            self.bot.reply_to(message, f"❌ فایل JSON معتبر نیست.\nخطا: {str(e)}\n\n" + self._quiz_upload_instructions())
        except Exception as e:
            self.clear_state(uid)
            self.bot.reply_to(message, f"❌ خطا: {str(e)}")
        return True

    # ---------- ثبت هندلرها در bot ----------
    def register_handlers(self):
        """همه هندلرهای مربوط به کوییز را به bot متصل می‌کند."""
        # دستورات
        self.bot.message_handler(commands=["addquiz"])(self.cmd_add_quiz)
        self.bot.message_handler(commands=["quizlist"])(self.cmd_quiz_list)
        self.bot.message_handler(commands=["delquiz"])(self.cmd_del_quiz)
        self.bot.message_handler(commands=["quiz"], chat_types=["group", "supergroup"])(self.cmd_quiz_setup)
        self.bot.message_handler(commands=["quizrandom"], chat_types=["group", "supergroup"])(self.cmd_quiz_random_shortcut)
        self.bot.message_handler(commands=["setquizadmin"], chat_types=["group", "supergroup"])(self.cmd_set_quiz_admin)

        # کالبک‌ها
        self.bot.callback_query_handler(func=lambda call: call.data.startswith("qzans:"))(self.cb_quiz_answer)
        self.bot.callback_query_handler(func=lambda call: call.data.startswith("qzmode:"))(self.cb_quiz_mode)
        self.bot.callback_query_handler(func=lambda call: call.data.startswith("qzpage:"))(self.cb_quiz_page)
        self.bot.callback_query_handler(func=lambda call: call.data.startswith("qzsel:"))(self.cb_quiz_select)
        self.bot.callback_query_handler(func=lambda call: call.data.startswith("qzconfirm:"))(self.cb_quiz_confirm)
