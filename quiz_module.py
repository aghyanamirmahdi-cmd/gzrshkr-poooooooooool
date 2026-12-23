# -*- coding: utf-8 -*-

import html
import json
import random
import re
import traceback
import threading
import time as time_module
from typing import List, Optional, Dict, Any, Tuple

from telebot import types, TeleBot


def _h(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=False)


def _parse_correct(raw, options: List[str]) -> Optional[int]:
    """اندیس گزینه‌ی درست (از صفر). عدد، متن دقیق گزینه، یا الف/ب/ج/د و a/b/c/d. نامشخص = None."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, float) and not raw.is_integer():
        return None
    text = str(int(raw) if isinstance(raw, float) else raw).strip()
    if isinstance(raw, str) and not re.fullmatch(r"\d+", text) and text in options:
        return options.index(text)
    if re.fullmatch(r"\d+", text):
        idx = int(text)
        return idx if 0 <= idx < len(options) else None
    letters = {"الف": 0, "ا": 0, "ب": 1, "ج": 2, "د": 3, "a": 0, "b": 1, "c": 2, "d": 3}
    idx = letters.get(text.lower().rstrip(").-"))
    return idx if idx is not None and idx < len(options) else None


def _user_error(e: BaseException, what: str = "مشکلی پیش آمد.") -> str:
    """جزئیات خطا را فقط در لاگ ثبت می‌کند و پیام کوتاه و بی‌خطر برای کاربر برمی‌گرداند."""
    try:
        import traceback
        print("[error] " + "".join(traceback.format_exception(type(e), e, e.__traceback__)).strip())
    except Exception:
        print(f"[error] {e!r}")
    return f"❌ {what} لطفاً دوباره تلاش کن."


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

        self.QUIZ_PAGE_SIZE = 8
        self.QUIZ_ADMIN_SET_PHRASE = "تنظیم دکتر ناسا"
        self.QUIZ_JSON_TEMPLATE = (
            "[\n"
            '  {"subject": "زیست", "q": "پایتخت ایران کجاست؟", "o": ["اصفهان", "تهران", "شیراز", "مشهد"], "a": 1, "e": "تهران پایتخت ایران است."},\n'
            '  {"subject": "ریاضی", "q": "۲ + ۲ چند می‌شود؟", "o": ["۳", "۴"], "a": 1}\n'
            "]"
        )
        self.active_quizzes = {}
        self.quiz_registrations = {}  # {session_id: {"chat_id": int, "created_by": int, "count": int, "subject": str, "participants": list, "message_id": int, "start_time": float}}

        self.SUBJECTS_PER_PAGE = 13

    # ========== توابع کمکی ==========

    def _safe_send(self, chat_id, text, **kwargs):
        try:
            return self.bot.send_message(chat_id, text, **kwargs)
        except Exception as e:
            print(f"خطا در ارسال پیام: {e}")
            traceback.print_exc()
            return None

    def _safe_edit(self, chat_id, message_id, text, **kwargs):
        try:
            return self.bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, **kwargs)
        except Exception as e:
            print(f"خطا در ویرایش پیام: {e}")
            return None

    def _safe_edit_reply_markup(self, chat_id, message_id, reply_markup):
        try:
            return self.bot.edit_message_reply_markup(chat_id, message_id, reply_markup=reply_markup)
        except Exception as e:
            print(f"خطا در ویرایش کیبورد: {e}")
            return None

    def _safe_reply(self, message, text, **kwargs):
        try:
            return self.bot.reply_to(message, text, **kwargs)
        except Exception as e:
            print(f"خطا در پاسخ به پیام: {e}")
            return None

    def _safe_answer_callback(self, call, text, show_alert=False):
        try:
            if text and len(text) > 190:          # سقف تلگرام ۲۰۰ نویسه است
                text = text[:189] + "…"
            self.bot.answer_callback_query(call.id, text, show_alert=show_alert)
        except Exception as e:
            print(f"خطا در پاسخ به کالبک: {e}")

    def _quiz_upload_instructions(self) -> str:
        return (
            "📝 <b>افزودن سوال به بانک کوییز</b>\n\n"
            "فقط از طریق فایل <code>.json</code> با ساختار زیر می‌توانید سوال اضافه کنید:\n"
            f"<code>{self.QUIZ_JSON_TEMPLATE}</code>\n\n"
            "توضیح فیلدها:\n"
            "• <b>subject</b> = نام درس (مثلاً زیست، ریاضی)\n"
            "• <b>q</b> = متن سوال\n"
            "• <b>o</b> = لیست گزینه‌ها\n"
            "• <b>a</b> = جواب درست: شماره‌ی گزینه (شمارش از صفر)، متن دقیق گزینه، یا الف/ب/ج/د\n"
            "• <b>e</b> = توضیح جواب (اختیاری)\n\n"
            "برای افزودن چند سوال با هم، همه را داخل یک آرایه [ ] مثل نمونه بالا بفرست.\n\n"
            "برای لغو: /cancel"
        )

    def _first_present(self, item: Dict, keys: List[str]):
        for k in keys:
            if k in item and item[k] is not None:
                return item[k]
        return None

    def _quiz_admin_menu(self, uid: int):
        try:
            kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
            kb.row("📝 آپلود سوال", "🗑 حذف سوال")
            kb.row("📚 لیست سوالات", "➕ درس جدید")
            kb.row("📊 لیست درس‌ها", "↩️ بازگشت")
            return kb
        except Exception as e:
            print(f"خطا در ساخت منوی دستیار: {e}")
            return None

    # ========== مدیریت درس‌ها ==========

    def get_all_subjects(self) -> List[Dict[str, Any]]:
        try:
            rows = self.db_exec("SELECT rowid, name FROM subjects ORDER BY name", fetchall=True) or []
            return [{"id": r["rowid"], "name": r["name"]} for r in rows]
        except Exception as e:
            print(f"خطا در دریافت لیست درس‌ها: {e}")
            traceback.print_exc()
            return []

    def add_subject(self, name: str) -> bool:
        try:
            name = name.strip()
            if not name:
                return False
            self.db_exec(
                "INSERT OR IGNORE INTO subjects (name, created_at) VALUES (?, ?)",
                (name, self.dt_str()),
            )
            return True
        except Exception as e:
            print(f"خطا در افزودن درس: {e}")
            traceback.print_exc()
            return False

    def delete_subject(self, name: str) -> bool:
        try:
            name = name.strip()
            if not name:
                return False
            self.db_exec("DELETE FROM quizzes WHERE subject=?", (name,))
            self.db_exec("DELETE FROM subjects WHERE name=?", (name,))
            return True
        except Exception as e:
            print(f"خطا در حذف درس: {e}")
            traceback.print_exc()
            return False

    # ========== مدیریت سوالات ==========

    def add_quiz_items_from_data(self, data: Any, added_by: int) -> Tuple[int, List[str]]:
        try:
            if not isinstance(data, list):
                data = [data]

            added = 0
            subjects = set()
            self.last_skipped = []          # [(شماره‌ی سوال، دلیل)]
            for no, item in enumerate(data, 1):
                if not isinstance(item, dict):
                    self.last_skipped.append((no, "ساختار سوال درست نیست"))
                    continue
                subject = str(item.get("subject") or item.get("درس") or "عمومی").strip()
                q = str(item.get("q") or item.get("question") or "").strip()
                options = item.get("o") or item.get("options") or []
                explanation = str(item.get("e") or item.get("explanation") or "").strip()
                correct_raw = self._first_present(item, ["a", "answer", "correct_index", "correct"])

                if not q or not isinstance(options, list):
                    self.last_skipped.append((no, "متن سوال یا گزینه‌ها ناقص است"))
                    continue
                options = [str(o).strip() for o in options if o is not None]
                if len(options) < 2 or any(not o for o in options):
                    self.last_skipped.append((no, "حداقل دو گزینه‌ی غیرخالی لازم است"))
                    continue

                correct = _parse_correct(correct_raw, options)
                # جواب نامعتبر فقط همان سوال را رد می‌کند، نه کل فایل را
                if correct is None:
                    self.last_skipped.append((no, "جواب درست مشخص نیست یا خارج از گزینه‌هاست"))
                    continue

                # Shuffle options but keep track of correct index
                options_copy = options[:]
                indices = list(range(len(options_copy)))
                random.shuffle(indices)
                shuffled_options = [options_copy[i] for i in indices]
                # Find new index of correct answer
                new_correct = indices.index(correct)

                self.db_exec(
                    """
                    INSERT INTO quizzes (subject, question, options, correct_index, explanation, added_by, added_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (subject, q, json.dumps(shuffled_options, ensure_ascii=False), new_correct, explanation, added_by, self.dt_str()),
                )
                added += 1
                subjects.add(subject)

            for subj in subjects:
                self.db_exec(
                    "INSERT OR IGNORE INTO subjects (name, created_at) VALUES (?, ?)",
                    (subj, self.dt_str()),
                )

            return added, list(subjects)
        except Exception as e:
            print(f"خطا در افزودن سوالات: {e}")
            traceback.print_exc()
            return 0, []

    def start_quiz_upload_flow(self, message):
        try:
            uid = message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return
            self.set_state(uid, "upload_quiz", {})
            self._safe_send(message.chat.id, self._quiz_upload_instructions())
        except Exception as e:
            print(f"خطا در start_quiz_upload_flow: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def start_delete_quiz_flow(self, message, uid: Optional[int] = None):
        try:
            uid = uid or message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return

            scoped = not self.is_admin(uid)
            if scoped:
                rows = self.db_exec(
                    "SELECT id, subject, question FROM quizzes WHERE added_by=? ORDER BY id DESC LIMIT 30",
                    (uid,), fetchall=True,
                ) or []
            else:
                rows = self.db_exec("SELECT id, subject, question FROM quizzes ORDER BY id DESC LIMIT 30", fetchall=True) or []

            if not rows:
                self._safe_send(
                    message.chat.id,
                    "⚠️ هیچ سوالی برای حذف پیدا نشد.",
                    reply_markup=self._quiz_admin_menu(uid) if self.is_quiz_admin_anywhere(uid) else None,
                )
                return

            lines = ["🗑 لیست سوالات (۳۰ مورد آخر" + (" - فقط سوالات خودت" if scoped else "") + "):\n"]
            for r in rows:
                subject = r["subject"] if "subject" in r.keys() else "عمومی"
                q_preview = (r["question"] or "")[:40]
                lines.append(f"#{r['id']} — [{_h(subject)}] {_h(q_preview)}")
            lines.append("\nآیدی عددی سوالی که می‌خواهی حذف کنی را بفرست.\nبرای حذف گروهی چند آیدی را با کاما جدا کن.\n\nبرای لغو: /cancel")
            self.set_state(uid, "delete_quiz_pick", {})
            self._safe_send(message.chat.id, "\n".join(lines))
        except Exception as e:
            print(f"خطا در start_delete_quiz_flow: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def show_quiz_list(self, message, uid: Optional[int] = None, subject: Optional[str] = None):
        try:
            uid = uid or message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return

            if self.is_admin(uid):
                if subject:
                    rows = self.db_exec(
                        "SELECT id, subject, question, added_by FROM quizzes WHERE subject=? ORDER BY id DESC LIMIT 50",
                        (subject,), fetchall=True,
                    ) or []
                    scope_note = f"سوالات درس {_h(subject)} (۵۰ مورد آخر)"
                else:
                    rows = self.db_exec("SELECT id, subject, question, added_by FROM quizzes ORDER BY id DESC LIMIT 50", fetchall=True) or []
                    scope_note = "همه‌ی بانک سوالات (۵۰ مورد آخر)"
            else:
                if subject:
                    rows = self.db_exec(
                        "SELECT id, subject, question, added_by FROM quizzes WHERE added_by=? AND subject=? ORDER BY id DESC LIMIT 50",
                        (uid, subject), fetchall=True,
                    ) or []
                    scope_note = f"سوالات درس {_h(subject)} که خودت اضافه کردی (۵۰ مورد آخر)"
                else:
                    rows = self.db_exec(
                        "SELECT id, subject, question, added_by FROM quizzes WHERE added_by=? ORDER BY id DESC LIMIT 50",
                        (uid,), fetchall=True,
                    ) or []
                    scope_note = "سوالاتی که خودت اضافه کردی (۵۰ مورد آخر)"

            if not rows:
                self._safe_send(message.chat.id, "هیچ سوالی پیدا نشد.")
                return

            lines = [f"📚 {scope_note}:\n"]
            for r in rows:
                preview = (r["question"] or "")[:40]
                subject = r["subject"] if "subject" in r.keys() else "عمومی"
                owner = f" | ثبت‌کننده: {r['added_by']}" if self.is_admin(uid) else ""
                lines.append(f"#{r['id']} — [{_h(subject)}] {_h(preview)}{owner}")
            lines.append("\nبرای حذف یک یا چند سوال: /delquiz")
            self._safe_send(message.chat.id, "\n".join(lines))
        except Exception as e:
            print(f"خطا در show_quiz_list: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    # ========== مدیریت دستیاران ==========

    def is_quiz_admin(self, chat_id: int, user_id: int) -> bool:
        try:
            if self.is_admin(user_id):
                return True
            row = self.db_exec("SELECT 1 FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id), fetchone=True)
            return row is not None
        except Exception as e:
            print(f"خطا در is_quiz_admin: {e}")
            return False

    def is_quiz_admin_anywhere(self, user_id: int) -> bool:
        try:
            if self.is_admin(user_id):
                return True
            row = self.db_exec("SELECT 1 FROM quiz_admins WHERE user_id=? LIMIT 1", (user_id,), fetchone=True)
            return row is not None
        except Exception as e:
            print(f"خطا در is_quiz_admin_anywhere: {e}")
            return False

    def add_quiz_admin(self, chat_id: int, user_id: int, added_by: int):
        try:
            self.db_exec(
                """
                INSERT INTO quiz_admins (chat_id, user_id, added_by, added_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id, user_id) DO UPDATE SET added_by=excluded.added_by, added_at=excluded.added_at
                """,
                (chat_id, user_id, added_by, self.dt_str()),
            )
        except Exception as e:
            print(f"خطا در add_quiz_admin: {e}")
            traceback.print_exc()

    def remove_quiz_admin(self, chat_id: int, user_id: int):
        try:
            self.db_exec("DELETE FROM quiz_admins WHERE chat_id=? AND user_id=?", (chat_id, user_id))
        except Exception as e:
            print(f"خطا در remove_quiz_admin: {e}")
            traceback.print_exc()

    def can_use_quiz(self, chat_id: int, user_id: int) -> bool:
        try:
            return self.is_admin(user_id) or self.is_quiz_admin(chat_id, user_id)
        except Exception as e:
            print(f"خطا در can_use_quiz: {e}")
            return False

    # ========== مدیریت اعضای گروه ==========

    def track_group_member(self, chat_id: int, user):
        try:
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
        except Exception as e:
            print(f"خطا در track_group_member: {e}")
            traceback.print_exc()

    def get_all_users(self) -> List[Dict[str, Any]]:
        try:
            rows = self.db_exec(
                """
                SELECT user_id, first_name, username 
                FROM users 
                WHERE user_id IN (SELECT user_id FROM allowed_users) 
                   OR user_id IN (SELECT user_id FROM quiz_admins)
                ORDER BY first_name ASC
                """, fetchall=True
            ) or []
            return [{"id": r["user_id"], "name": r["first_name"] or r["username"] or str(r["user_id"])} for r in rows]
        except Exception as e:
            print(f"خطا در دریافت لیست کاربران: {e}")
            traceback.print_exc()
            return []

    # ========== سشن کوییز ==========

    def pick_question_for_user(self, session_id: int, user_id: int, subject: Optional[str] = None):
        try:
            if subject:
                row = self.db_exec(
                    """
                    SELECT * FROM quizzes
                    WHERE subject=? AND id NOT IN (
                        SELECT question_id FROM quiz_round_assignments
                        WHERE session_id=? AND user_id=?
                    )
                    ORDER BY RANDOM() LIMIT 1
                    """,
                    (subject, session_id, user_id), fetchone=True,
                )
                if not row:
                    row = self.db_exec(
                        "SELECT * FROM quizzes WHERE subject=? ORDER BY RANDOM() LIMIT 1",
                        (subject,), fetchone=True,
                    )
            else:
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
        except Exception as e:
            print(f"خطا در pick_question_for_user: {e}")
            traceback.print_exc()
            return None

    def start_quiz_round(self, session_id: int):
        try:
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

            # انتخاب یک سوال برای این دور (همان سوال برای همه)
            subject = session["subject"] if session["subject"] else None
            # برای انتخاب سوال، از اولین کاربر استفاده می‌کنیم تا سوال یکسان باشد
            first_user = users[0]
            q = self.pick_question_for_user(session_id, first_user["user_id"], subject)
            if not q:
                # اگر سوالی نبود، دور بعدی را شروع کن
                self.start_quiz_round(session_id)
                return

            options = json.loads(q["options"])
            explanation = q["explanation"] or ""

            kb = types.InlineKeyboardMarkup(row_width=1)
            for i, opt in enumerate(options):
                kb.add(types.InlineKeyboardButton(opt, callback_data=f"qzans:{session_id}:{round_num}:{i}"))

            question_text = (
                f"❓ <b>سوال {round_num}/{total_rounds}</b>\n\n"
                f"{_h(q['question'])}\n\n"
                f"لطفاً گزینه درست را انتخاب کنید:"
            )
            sent_msg = self._safe_send(chat_id, question_text, reply_markup=kb, parse_mode="HTML")

            if sent_msg:
                for u in users:
                    uid = int(u["user_id"])
                    self.db_exec(
                        """
                        INSERT INTO quiz_round_assignments
                        (session_id, round_num, user_id, question_id, chat_id, message_id, answered)
                        VALUES (?, ?, ?, ?, ?, ?, 0)
                        """,
                        (session_id, round_num, uid, q["id"], chat_id, sent_msg.message_id),
                    )

            def advance_after_timeout():
                time_module.sleep(20)
                remaining = self.db_exec(
                    "SELECT COUNT(*) AS c FROM quiz_round_assignments WHERE session_id=? AND round_num=? AND answered=0",
                    (session_id, round_num), fetchone=True,
                )["c"]
                if remaining > 0:
                    self.db_exec(
                        "UPDATE quiz_round_assignments SET answered=1 WHERE session_id=? AND round_num=? AND answered=0",
                        (session_id, round_num),
                    )
                self.start_quiz_round(session_id)

            threading.Thread(target=advance_after_timeout, daemon=True).start()

        except Exception as e:
            print(f"خطا در start_quiz_round: {e}")
            traceback.print_exc()

    def finalize_quiz_session(self, session_id: int):
        try:
            session = self.db_exec("SELECT * FROM quiz_sessions WHERE id=?", (session_id,), fetchone=True)
            if not session:
                return
            self.db_exec("UPDATE quiz_sessions SET status='finished' WHERE id=?", (session_id,))
            chat_id = int(session["chat_id"])

            users = self.db_exec("SELECT * FROM quiz_session_users WHERE session_id=?", (session_id,), fetchall=True) or []
            if not users:
                self._safe_send(chat_id, "⚠️ هیچ کاربری در کوییز شرکت نکرد.")
                if session_id in self.active_quizzes:
                    del self.active_quizzes[session_id]
                return

            assignments = self.db_exec(
                """
                SELECT 
                    qa.round_num,
                    qa.user_id,
                    qa.chosen_index,
                    qa.correct,
                    qz.question,
                    qz.options,
                    qz.correct_index,
                    qz.explanation,
                    u.first_name,
                    u.username
                FROM quiz_round_assignments qa
                JOIN quizzes qz ON qa.question_id = qz.id
                JOIN users u ON qa.user_id = u.user_id
                WHERE qa.session_id = ?
                ORDER BY qa.round_num, qa.user_id
                """,
                (session_id,), fetchall=True,
            ) or []

            if not assignments:
                self._safe_send(chat_id, "⚠️ هیچ داده‌ای برای این کوییز یافت نشد.")
                if session_id in self.active_quizzes:
                    del self.active_quizzes[session_id]
                return

            rounds_data = {}
            user_scores = {}
            for row in assignments:
                round_num = row["round_num"]
                user_id = row["user_id"]
                chosen = row["chosen_index"]
                correct = row["correct"]
                q_text = row["question"]
                options = json.loads(row["options"])
                correct_index = row["correct_index"]
                explanation = row["explanation"] or ""
                first_name = row["first_name"] or ""
                username = row["username"] or ""
                try:   # آیدی (@یوزرنیم) فقط اگر خود فرد در تنظیمات اجازه داده باشد
                    _opt = self.db_exec("SELECT show_id_in_ranking, display_nickname FROM users WHERE user_id=?", (user_id,), fetchone=True)
                    _show_id = bool(_opt and int(_opt["show_id_in_ranking"] or 0))
                    first_name = ((_opt["display_nickname"] if _opt else "") or "").strip() or first_name
                except Exception:
                    _show_id = False
                if _show_id and username:
                    user_name = f"{first_name} (@{username})" if first_name else f"@{username}"
                else:
                    user_name = first_name or "کاربر"

                if round_num not in rounds_data:
                    rounds_data[round_num] = {
                        "question": q_text,
                        "options": options,
                        "correct_index": correct_index,
                        "explanation": explanation,
                        "users": {}
                    }
                rounds_data[round_num]["users"][user_id] = {
                    "name": user_name,
                    "chosen": chosen,
                    "correct": correct,
                    "user_id": user_id
                }

                if user_id not in user_scores:
                    user_scores[user_id] = {"name": user_name, "score": 0, "total": 0}
                user_scores[user_id]["total"] += 1
                if correct == 1:
                    user_scores[user_id]["score"] += 1

            result_parts = []
            result_parts.append("🏁 <b>نتیجه کوییز</b>\n")
            result_parts.append("📊 <b>امتیازات نهایی</b>")
            sorted_scores = sorted(user_scores.items(), key=lambda x: (-x[1]["score"], x[0]))
            _score_lines = []
            for idx, (uid, data) in enumerate(sorted_scores, 1):
                medal = ["🥇", "🥈", "🥉"][idx-1] if idx <= 3 else f"{idx}."
                pct = int(round(data["score"] * 100 / data["total"])) if data["total"] else 0
                _nm = f"<b>{_h(data['name'])}</b>" if idx <= 3 else _h(data["name"])
                _score_lines.append(f"{medal} {_nm} — {data['score']}/{data['total']} <i>({pct}٪)</i>")
            result_parts.append("<blockquote>" + "\n".join(_score_lines[:25]) + "</blockquote>")
            result_parts.append("\n" + "═"*30 + "\n")

            for round_num in sorted(rounds_data.keys()):
                rdata = rounds_data[round_num]
                result_parts.append(
                    f"❓ <b>سوال {round_num}:</b> {_h(rdata['question'])}"
                )
                result_parts.append(f"✅ <b>پاسخ درست:</b> {_h(rdata['options'][rdata['correct_index']])}")
                if rdata['explanation']:
                    result_parts.append(f"💡 {_h(rdata['explanation'])}")
                result_parts.append("")

                for uid, udata in rdata["users"].items():
                    chosen_text = rdata['options'][udata['chosen']] if udata['chosen'] is not None else "پاسخ نداد"
                    correct_mark = "✅" if udata['correct'] == 1 else "❌"
                    result_parts.append(
                        f"{correct_mark} {_h(udata['name'])} — {_h(chosen_text)}"
                    )
                result_parts.append("")

            final_text = "\n".join(result_parts)
            max_len = 4000
            if len(final_text) > max_len:
                chunks = [""]
                for line in final_text.split("\n"):
                    if len(line) > max_len:
                        # خط از قبل escape شده؛ فقط تگ‌ها حذف و برش داده می‌شود (بدون escape دوباره)
                        line = re.sub(r"&[#a-zA-Z0-9]{0,8}$", "", re.sub(r"<[^>]+>", "", line)[:max_len - 1])
                    if len(chunks[-1]) + len(line) + 1 > max_len:
                        chunks.append("")
                    chunks[-1] += line + "\n"
                _carry = False   # blockquote باز در انتهای یک تکه را می‌بندد و در تکه‌ی بعد دوباره باز می‌کند
                for chunk in chunks:
                    if _carry:
                        chunk = "<blockquote>" + chunk
                    _carry = chunk.count("<blockquote>") > chunk.count("</blockquote>")
                    if _carry:
                        chunk += "</blockquote>"
                    self._safe_send(chat_id, chunk, parse_mode="HTML")
            else:
                self._safe_send(chat_id, final_text, parse_mode="HTML")

            for uid, data in user_scores.items():
                self.db_exec(
                    "INSERT INTO user_quiz_history (user_id, session_id, chat_id, correct_count, wrong_count, total, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (uid, session_id, chat_id, data["score"], data["total"]-data["score"], data["total"], self.dt_str()),
                )
                try:   # مدال‌های کوییز (غیرمسدودکننده؛ در ربات فرزند بی‌اثر است)
                    import bot_core as _bc
                    if not _bc.IS_CHILD_BOT:
                        import medals as _medals
                        _medals.on_activity(int(uid))
                except Exception as _e:
                    print(f"medals quiz hook error: {_e!r}")

            if session_id in self.active_quizzes:
                del self.active_quizzes[session_id]

        except Exception as e:
            print(f"خطا در finalize_quiz_session: {e}")
            traceback.print_exc()
            self._safe_send(chat_id, _user_error(e, "تولید پاسخنامه با مشکل مواجه شد."))

    def cancel_quiz_session(self, session_id: int, chat_id: int):
        try:
            session = self.db_exec("SELECT * FROM quiz_sessions WHERE id=?", (session_id,), fetchone=True)
            if not session or session["status"] != "active":
                self._safe_send(chat_id, "این کوییز قبلاً تمام شده یا وجود ندارد.")
                return
            self.db_exec("UPDATE quiz_sessions SET status='cancelled' WHERE id=?", (session_id,))
            if session_id in self.active_quizzes:
                del self.active_quizzes[session_id]
            self._safe_send(chat_id, "❌ کوییز با موفقیت لغو شد.")
        except Exception as e:
            print(f"خطا در cancel_quiz_session: {e}")
            traceback.print_exc()
            self._safe_send(chat_id, _user_error(e, "لغو کوییز با مشکل مواجه شد."))

    def launch_quiz_session(self, chat_id: int, created_by: int, count: int, user_ids: List[int], subject: Optional[str] = None):
        try:
            self.db_exec(
                "INSERT INTO quiz_sessions (chat_id, created_by, total_rounds, current_round, status, created_at, subject) VALUES (?, ?, ?, 0, 'active', ?, ?)",
                (chat_id, created_by, count, self.dt_str(), subject),
            )
            session_id = self.db_exec("SELECT last_insert_rowid() AS id", fetchone=True)["id"]
            self.active_quizzes[session_id] = chat_id

            names = []
            for uid in user_ids:
                member = self.db_exec("SELECT * FROM users WHERE user_id=?", (uid,), fetchone=True)
                name = (member["first_name"] if member else "") or ""
                username = member["username"] if member else ""
                self.db_exec(
                    "INSERT OR IGNORE INTO quiz_session_users (session_id, user_id, first_name, username) VALUES (?, ?, ?, ?)",
                    (session_id, uid, name, username),
                )
                names.append(self.user_link(uid, name or str(uid)))

            subject_text = f" (درس: {_h(subject)})" if subject else ""
            self._safe_send(
                chat_id,
                f"🎯 کوییز شروع شد!{subject_text}\nهر نفر <b>{count}</b> سوال جواب می‌دهد.\nشرکت‌کنندگان:\n" + "\n".join(names),
                parse_mode="HTML",
            )
            self.start_quiz_round(session_id)
        except Exception as e:
            print(f"خطا در launch_quiz_session: {e}")
            traceback.print_exc()
            self._safe_send(chat_id, _user_error(e, "شروع کوییز با مشکل مواجه شد."))

    # ========== سیستم ثبت‌نام کوییز ==========

    def start_quiz_registration(self, chat_id: int, created_by: int, count: int, subject: Optional[str] = None):
        try:
            session_id = f"reg_{chat_id}_{created_by}_{int(time_module.time())}"
            self.quiz_registrations[session_id] = {
                "chat_id": chat_id,
                "created_by": created_by,
                "count": count,
                "subject": subject,
                "participants": [],
                "start_time": time_module.time(),
            }

            subject_text = f" (درس: {_h(subject)})" if subject else ""
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("✅ شرکت در کوییز", callback_data=f"quiz_register:{session_id}"))
            kb.add(types.InlineKeyboardButton("▶️ شروع فوری", callback_data=f"quiz_start_now:{session_id}"))
            kb.add(types.InlineKeyboardButton("❌ لغو کوییز", callback_data=f"quiz_cancel_reg:{session_id}"))

            msg = self._safe_send(
                chat_id,
                f"🧠 <b>ثبت‌نام کوییز آغاز شد!</b>{subject_text}\n\n"
                f"هر نفر <b>{count}</b> سوال جواب می‌دهد.\n\n"
                "✅ برای شرکت در کوییز، روی دکمه زیر کلیک کنید.\n"
                "▶️ برای شروع فوری کوییز (بدون انتظار) کلیک کنید.\n"
                "⏳ زمان ثبت‌نام: ۶۰ ثانیه",
                reply_markup=kb,
                parse_mode="HTML",
            )

            if msg:
                self.quiz_registrations[session_id]["message_id"] = msg.message_id

            def end_registration():
                time_module.sleep(60)
                self.finish_quiz_registration(session_id)

            threading.Thread(target=end_registration, daemon=True).start()

        except Exception as e:
            print(f"خطا در start_quiz_registration: {e}")
            traceback.print_exc()
            self._safe_send(chat_id, _user_error(e, "شروع ثبت‌نام با مشکل مواجه شد."))

    def finish_quiz_registration(self, session_id: str):
        try:
            if session_id not in self.quiz_registrations:
                return

            data = self.quiz_registrations[session_id]
            chat_id = data["chat_id"]
            participants = data["participants"]

            if not participants:
                self._safe_send(chat_id, "⚠️ هیچ کسی در کوییز ثبت‌نام نکرد. کوییز لغو شد.")
                del self.quiz_registrations[session_id]
                return

            try:
                self._safe_edit(
                    chat_id,
                    data["message_id"],
                    f"✅ ثبت‌نام کوییز به پایان رسید.\n\nتعداد شرکت‌کنندگان: <b>{len(participants)}</b> نفر",
                    parse_mode="HTML",
                    reply_markup=None,
                )
            except Exception:
                pass

            self.launch_quiz_session(chat_id, data["created_by"], data["count"], participants, data["subject"])
            del self.quiz_registrations[session_id]

        except Exception as e:
            print(f"خطا در finish_quiz_registration: {e}")
            traceback.print_exc()

    def register_user_for_quiz(self, call: types.CallbackQuery):
        try:
            _, session_id = call.data.split(":", 1)
            if session_id not in self.quiz_registrations:
                self._safe_answer_callback(call, "❌ این کوییز منقضی شده یا وجود ندارد.", show_alert=True)
                return

            data = self.quiz_registrations[session_id]
            user_id = call.from_user.id

            if user_id in data["participants"]:
                self._safe_answer_callback(call, "✅ شما قبلاً ثبت‌نام کرده‌اید.", show_alert=True)
                return

            data["participants"].append(user_id)

            try:
                self._safe_edit(
                    data["chat_id"],
                    data["message_id"],
                    f"🧠 <b>ثبت‌نام کوییز</b>\n\n"
                    f"تعداد شرکت‌کنندگان: <b>{len(data['participants'])}</b> نفر\n\n"
                    "✅ برای شرکت در کوییز، روی دکمه زیر کلیک کنید.\n"
                    "▶️ برای شروع فوری کلیک کنید.\n"
                    "⏳ زمان ثبت‌نام: ۶۰ ثانیه",
                    parse_mode="HTML",
                    reply_markup=types.InlineKeyboardMarkup().add(
                        types.InlineKeyboardButton("✅ شرکت در کوییز", callback_data=f"quiz_register:{session_id}")
                    ).add(
                        types.InlineKeyboardButton("▶️ شروع فوری", callback_data=f"quiz_start_now:{session_id}")
                    ).add(
                        types.InlineKeyboardButton("❌ لغو کوییز", callback_data=f"quiz_cancel_reg:{session_id}")
                    ),
                )
            except Exception:
                pass

            self._safe_answer_callback(call, f"✅ ثبت‌نام شدید! ({len(data['participants'])} نفر)", show_alert=False)

        except Exception as e:
            print(f"خطا در register_user_for_quiz: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def start_quiz_now(self, call: types.CallbackQuery):
        try:
            _, session_id = call.data.split(":", 1)
            if session_id not in self.quiz_registrations:
                self._safe_answer_callback(call, "❌ این کوییز وجود ندارد.", show_alert=True)
                return

            data = self.quiz_registrations[session_id]
            user_id = call.from_user.id

            if user_id != data["created_by"] and not self.is_admin(user_id):
                self._safe_answer_callback(call, "⛔ فقط سازنده کوییز یا ادمین می‌تواند شروع فوری کند.", show_alert=True)
                return

            self._safe_answer_callback(call, "▶️ شروع فوری کوییز...", show_alert=False)
            self.finish_quiz_registration(session_id)

        except Exception as e:
            print(f"خطا در start_quiz_now: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cancel_quiz_registration(self, call: types.CallbackQuery):
        try:
            _, session_id = call.data.split(":", 1)
            if session_id not in self.quiz_registrations:
                self._safe_answer_callback(call, "❌ این کوییز وجود ندارد.", show_alert=True)
                return

            data = self.quiz_registrations[session_id]
            user_id = call.from_user.id

            if user_id != data["created_by"] and not self.is_admin(user_id):
                self._safe_answer_callback(call, "⛔ فقط سازنده کوییز یا ادمین می‌تواند لغو کند.", show_alert=True)
                return

            self._safe_send(data["chat_id"], "❌ کوییز توسط ادمین لغو شد.")
            try:
                self._safe_edit(
                    data["chat_id"],
                    data["message_id"],
                    "❌ کوییز لغو شد.",
                    reply_markup=None,
                )
            except Exception:
                pass

            del self.quiz_registrations[session_id]
            self._safe_answer_callback(call, "✅ کوییز لغو شد.")

        except Exception as e:
            print(f"خطا در cancel_quiz_registration: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    # ========== هندلرهای دستورات ==========

    def cmd_add_quiz(self, message):
        try:
            uid = message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return
            if message.chat.type in ("group", "supergroup"):
                self._safe_reply(message, "❌ این دستور را در چت خصوصی با ربات بزنید.")
                return
            self.start_quiz_upload_flow(message)
        except Exception as e:
            print(f"خطا در cmd_add_quiz: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_quiz_list(self, message):
        try:
            uid = message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return
            if message.chat.type in ("group", "supergroup"):
                self._safe_reply(message, "❌ این دستور را در چت خصوصی با ربات بزنید.")
                return
            subjects = self.get_all_subjects()
            if not subjects:
                self.show_quiz_list(message, uid)
                return
            kb = types.InlineKeyboardMarkup(row_width=2)
            kb.add(types.InlineKeyboardButton("📚 همه سوالات", callback_data="quizlist:all:"))
            for subj in subjects:
                kb.add(types.InlineKeyboardButton(subj["name"], callback_data=f"quizlist:{subj['id']}:"))
            kb.add(types.InlineKeyboardButton("🔙 بازگشت", callback_data="quiz_back"))
            self._safe_send(message.chat.id, "📚 لیست سوالات را بر اساس درس انتخاب کن:", reply_markup=kb)
        except Exception as e:
            print(f"خطا در cmd_quiz_list: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_del_quiz(self, message):
        try:
            uid = message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return
            if message.chat.type in ("group", "supergroup"):
                self._safe_reply(message, "❌ این دستور را در چت خصوصی با ربات بزنید.")
                return
            self.start_delete_quiz_flow(message, uid)
        except Exception as e:
            print(f"خطا در cmd_del_quiz: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_add_subject(self, message):
        try:
            uid = message.from_user.id
            if not self.is_quiz_admin_anywhere(uid):
                self._safe_reply(message, "⛔ شما دسترسی به این بخش را ندارید.")
                return
            if message.chat.type in ("group", "supergroup"):
                self._safe_reply(message, "❌ این دستور را در چت خصوصی با ربات بزنید.")
                return
            self.set_state(uid, "add_subject", {})
            self._safe_send(message.chat.id, "📝 نام درس جدید را بفرست.\n\nبرای لغو: /cancel")
        except Exception as e:
            print(f"خطا در cmd_add_subject: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_delete_subject(self, message):
        try:
            uid = message.from_user.id
            if not self.is_admin(uid):
                self._safe_reply(message, "⛔ فقط ادمین اصلی می‌تواند درس حذف کند.")
                return
            if message.chat.type in ("group", "supergroup"):
                self._safe_reply(message, "❌ این دستور را در چت خصوصی با ربات بزنید.")
                return
            subjects = self.get_all_subjects()
            if not subjects:
                self._safe_send(message.chat.id, "هیچ درسی ثبت نشده.")
                return
            kb = types.InlineKeyboardMarkup(row_width=2)
            for subj in subjects:
                kb.add(types.InlineKeyboardButton(f"❌ {subj['name']}", callback_data=f"delsubj:{subj['id']}"))
            kb.add(types.InlineKeyboardButton("🔙 بازگشت", callback_data="quiz_back"))
            self._safe_send(message.chat.id, "برای حذف یک درس و تمام سوالات آن، روی آن کلیک کن:", reply_markup=kb)
        except Exception as e:
            print(f"خطا در cmd_delete_subject: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_remove_quiz_admin(self, message):
        try:
            if not self.is_admin(message.from_user.id):
                self._safe_reply(message, "⛔ فقط ادمین اصلی می‌تواند دستیار حذف کند.")
                return
            chat_id = message.chat.id
            rows = self.db_exec("SELECT * FROM quiz_admins WHERE chat_id=?", (chat_id,), fetchall=True) or []
            if not rows:
                self._safe_send(message.chat.id, "هیچ دستیاری برای این گروه ثبت نشده است.")
                return
            kb = types.InlineKeyboardMarkup()
            for r in rows:
                uid = int(r["user_id"])
                user = self.db_exec("SELECT * FROM users WHERE user_id=?", (uid,), fetchone=True)
                name = self.user_link(uid, user["first_name"] if user else str(uid)) if user else str(uid)
                kb.add(types.InlineKeyboardButton(f"❌ حذف {name}", callback_data=f"remove_qa:{uid}"))
            kb.add(types.InlineKeyboardButton("🔙 بازگشت", callback_data="quiz_back"))
            self._safe_send(message.chat.id, "👤 لیست دستیاران - برای حذف کلیک کن:", parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            print(f"خطا در cmd_remove_quiz_admin: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_quiz_setup(self, message):
        try:
            chat_id = message.chat.id
            uid = message.from_user.id

            if not self.can_use_quiz(chat_id, uid):
                self._safe_reply(message, "⛔ فقط ادمین اصلی یا دستیاران کوییز این گروه می‌توانند کوییز شروع کنند.")
                return

            self.register_group(chat_id, message.chat.title or "", uid)

            total_q = self.db_exec("SELECT COUNT(*) AS c FROM quizzes", fetchone=True)["c"]
            if not total_q:
                self._safe_reply(message, "❌ هیچ سوالی در بانک سوالات نیست. با /addquiz در چت خصوصی با ربات سوال اضافه کن.")
                return

            subjects = self.get_all_subjects()
            if not subjects:
                self.set_state(uid, "quiz_setup_count", {"chat_id": chat_id, "subject": None})
                self._safe_reply(message, "🔢 چند سوال برای هر نفر بپرسم؟ یک عدد بفرست. مثال: 3")
                return

            page = 0
            st = self.get_state(uid)
            if st and st.get("state") == "quiz_subject_pagination":
                page = st["data"].get("page", 0)
            else:
                self.set_state(uid, "quiz_subject_pagination", {"page": 0})

            total_subjects = len(subjects)
            total_pages = (total_subjects + self.SUBJECTS_PER_PAGE - 1) // self.SUBJECTS_PER_PAGE
            start_idx = page * self.SUBJECTS_PER_PAGE
            end_idx = min(start_idx + self.SUBJECTS_PER_PAGE, total_subjects)
            page_subjects = subjects[start_idx:end_idx]

            kb = types.InlineKeyboardMarkup(row_width=2)
            for subj in page_subjects:
                kb.add(types.InlineKeyboardButton(subj["name"], callback_data=f"quiz_subject:{subj['id']}"))

            nav_buttons = []
            if page > 0:
                nav_buttons.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"quiz_subject_page:{page-1}"))
            if page + 1 < total_pages:
                nav_buttons.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"quiz_subject_page:{page+1}"))
            if nav_buttons:
                kb.row(*nav_buttons)

            self._safe_send(
                chat_id,
                f"📚 درس مورد نظر را انتخاب کن (صفحه {page+1}/{total_pages}):",
                reply_markup=kb
            )
        except Exception as e:
            print(f"خطا در cmd_quiz_setup: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    def cmd_quiz_random_shortcut(self, message):
        self._safe_reply(message, "❌ این دستور حذف شده است. لطفاً از /quiz استفاده کنید.")

    def cmd_set_quiz_admin(self, message):
        try:
            if not self.is_admin(message.from_user.id):
                self._safe_reply(message, "⛔ فقط ادمین اصلی ربات می‌تواند دستیار کوییز تعیین کند.")
                return
            if not message.reply_to_message:
                self._safe_reply(message, "❌ روی پیام کاربر موردنظر ریپلای کن و دوباره /setquizadmin بزن.")
                return
            target = message.reply_to_message.from_user
            if target.is_bot:
                self._safe_reply(message, "❌ نمی‌شود بات را دستیار کوییز کرد.")
                return
            self.track_group_member(message.chat.id, target)
            if self.is_quiz_admin(message.chat.id, target.id):
                self.remove_quiz_admin(message.chat.id, target.id)
                self._safe_reply(message, f"❌ {self.user_link(target.id, target.first_name)} از دستیاران کوییز حذف شد.", parse_mode="HTML")
            else:
                self.add_quiz_admin(message.chat.id, target.id, message.from_user.id)
                self._safe_reply(
                    message,
                    f"✅ {self.user_link(target.id, target.first_name)} حالا می‌تواند دستورات کوییز (/quiz) را در این گروه اجرا کند.",
                    parse_mode="HTML",
                )
        except Exception as e:
            print(f"خطا در cmd_set_quiz_admin: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))

    # ========== کالبک‌های کوییز ==========

    def cb_quiz_answer(self, call):
        try:
            _, session_id_s, round_num_s, choice_s = call.data.split(":")
            session_id = int(session_id_s)
            round_num = int(round_num_s)
            choice = int(choice_s)
            user_id = call.from_user.id

            assignment = self.db_exec(
                "SELECT * FROM quiz_round_assignments WHERE session_id=? AND round_num=? AND user_id=? AND answered=0",
                (session_id, round_num, user_id), fetchone=True,
            )
            if not assignment:
                self._safe_answer_callback(call, "❌ شما قبلاً پاسخ داده‌اید یا در این دور ثبت نشده‌اید.", show_alert=True)
                return

            self.db_exec(
                "UPDATE quiz_round_assignments SET answered=1, chosen_index=?, answered_at=? WHERE id=?",
                (choice, self.dt_str(), assignment["id"]),
            )

            q = self.db_exec("SELECT * FROM quizzes WHERE id=?", (assignment["question_id"],), fetchone=True)
            if not q:
                self._safe_answer_callback(call, "❌ سوال پیدا نشد.", show_alert=True)
                return

            correct_index = int(q["correct_index"])
            is_correct = (choice == correct_index)
            if is_correct:
                self.db_exec(
                    "UPDATE quiz_round_assignments SET correct=1 WHERE id=?",
                    (assignment["id"],)
                )
                result_text = "✅ درست!"
            else:
                result_text = f"❌ غلط! پاسخ درست: {json.loads(q['options'])[correct_index]}"

            self._safe_answer_callback(call, result_text, show_alert=False)

            # بررسی اینکه آیا همه پاسخ داده‌اند (برای پیشبرد خودکار توسط تایمر انجام می‌شود)

        except Exception as e:
            print(f"خطا در cb_quiz_answer: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cb_quiz_subject(self, call):
        try:
            _, subject_id = call.data.split(":", 1)
            uid = call.from_user.id
            chat_id = call.message.chat.id
            subject_name = None
            if subject_id != "all":
                row = self.db_exec("SELECT name FROM subjects WHERE rowid=?", (subject_id,), fetchone=True)
                if row:
                    subject_name = row["name"]
            
            self.set_state(uid, "quiz_setup_count", {"chat_id": chat_id, "subject": subject_name})
            try:
                self._safe_edit(
                    chat_id,
                    call.message.message_id,
                    "🔢 چند سوال برای هر نفر بپرسم؟ یک عدد بفرست. مثال: 3",
                    reply_markup=None,
                )
            except Exception:
                self._safe_send(chat_id, "🔢 چند سوال برای هر نفر بپرسم؟ یک عدد بفرست. مثال: 3")
            self._safe_answer_callback(call, "✅ درس انتخاب شد")
        except Exception as e:
            print(f"خطا در cb_quiz_subject: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cb_quiz_subject_page(self, call):
        try:
            _, page_s = call.data.split(":", 1)
            page = int(page_s)
            uid = call.from_user.id
            chat_id = call.message.chat.id

            self.set_state(uid, "quiz_subject_pagination", {"page": page})

            subjects = self.get_all_subjects()
            total_pages = (len(subjects) + self.SUBJECTS_PER_PAGE - 1) // self.SUBJECTS_PER_PAGE
            start_idx = page * self.SUBJECTS_PER_PAGE
            end_idx = min(start_idx + self.SUBJECTS_PER_PAGE, len(subjects))
            page_subjects = subjects[start_idx:end_idx]

            kb = types.InlineKeyboardMarkup(row_width=2)
            for subj in page_subjects:
                kb.add(types.InlineKeyboardButton(subj["name"], callback_data=f"quiz_subject:{subj['id']}"))

            nav_buttons = []
            if page > 0:
                nav_buttons.append(types.InlineKeyboardButton("◀️ قبلی", callback_data=f"quiz_subject_page:{page-1}"))
            if page + 1 < total_pages:
                nav_buttons.append(types.InlineKeyboardButton("بعدی ▶️", callback_data=f"quiz_subject_page:{page+1}"))
            if nav_buttons:
                kb.row(*nav_buttons)

            self._safe_edit(
                chat_id,
                call.message.message_id,
                f"📚 درس مورد نظر را انتخاب کن (صفحه {page+1}/{total_pages}):",
                reply_markup=kb,
            )
            self._safe_answer_callback(call, "✅")
        except Exception as e:
            print(f"خطا در cb_quiz_subject_page: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cb_quiz_register(self, call):
        self.register_user_for_quiz(call)

    def cb_quiz_start_now(self, call):
        self.start_quiz_now(call)

    def cb_quiz_cancel_reg(self, call):
        self.cancel_quiz_registration(call)

    def cb_quiz_back(self, call):
        try:
            uid = call.from_user.id
            if self.is_quiz_admin_anywhere(uid):
                self._safe_send(call.message.chat.id, "🧠 منوی دستیار:", reply_markup=self._quiz_admin_menu(uid))
            else:
                self._safe_send(call.message.chat.id, "↩️ بازگشت به منوی اصلی:", reply_markup=self.main_menu_kb(uid))
            try:
                self.bot.delete_message(call.message.chat.id, call.message.message_id)
            except Exception:
                pass
            self._safe_answer_callback(call, "✅")
        except Exception as e:
            print(f"خطا در cb_quiz_back: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cb_quizlist(self, call):
        try:
            _, subject_id, _ = call.data.split(":", 2)
            uid = call.from_user.id
            subject_name = None
            if subject_id != "all":
                row = self.db_exec("SELECT name FROM subjects WHERE rowid=?", (subject_id,), fetchone=True)
                if row:
                    subject_name = row["name"]
            self.show_quiz_list(call.message, uid, subject_name)
            self._safe_answer_callback(call, "✅")
        except Exception as e:
            print(f"خطا در cb_quizlist: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cb_delsubj(self, call):
        try:
            _, subject_id = call.data.split(":", 1)
            if not self.is_admin(call.from_user.id):
                self._safe_answer_callback(call, "⛔ فقط ادمین اصلی می‌تواند درس حذف کند.", show_alert=True)
                return
            row = self.db_exec("SELECT name FROM subjects WHERE rowid=?", (subject_id,), fetchone=True)
            subject_name = row["name"] if row else subject_id
            if self.delete_subject(subject_name):
                self._safe_answer_callback(call, f"✅ درس {subject_name} و تمام سوالات آن حذف شد.")
                self._safe_edit(
                    call.message.chat.id,
                    call.message.message_id,
                    f"✅ درس {_h(subject_name)} و تمام سوالات آن حذف شد.",
                    reply_markup=None,
                )
            else:
                self._safe_answer_callback(call, f"❌ خطا در حذف درس {subject_name}", show_alert=True)
        except Exception as e:
            print(f"خطا در cb_delsubj: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    def cb_remove_qa(self, call):
        try:
            if not self.is_admin(call.from_user.id):
                self._safe_answer_callback(call, "⛔ دسترسی نداری.", show_alert=True)
                return
            target_id = int(call.data.split(":", 1)[1])
            chat_id = call.message.chat.id
            self.remove_quiz_admin(chat_id, target_id)
            self._safe_answer_callback(call, f"✅ دستیار {target_id} حذف شد.")
            try:
                self.bot.delete_message(chat_id, call.message.message_id)
            except Exception:
                pass
            self._safe_send(chat_id, f"✅ دستیار {target_id} با موفقیت حذف شد.", reply_markup=self.admin_kb() if self.is_admin(call.from_user.id) else None)
        except Exception as e:
            print(f"خطا در cb_remove_qa: {e}")
            traceback.print_exc()
            self._safe_answer_callback(call, _user_error(e), show_alert=True)

    # ========== توابع پردازش متن ==========

    def try_handle_quiz_group_text(self, message) -> bool:
        try:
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
                self._safe_reply(message, "❌ یک عدد معتبر بزرگ‌تر از صفر بفرست.")
                return True

            subject = data.get("subject")
            self.clear_state(uid)
            self.start_quiz_registration(message.chat.id, uid, count, subject)
            return True
        except Exception as e:
            print(f"خطا در try_handle_quiz_group_text: {e}")
            traceback.print_exc()
            self._safe_reply(message, _user_error(e))
            return True

    def handle_quiz_admin_only_state(self, message) -> bool:
        try:
            uid = message.from_user.id
            # توجه: اینجا نباید برای کاربر «مجاز»/ادمین return False شود؛ وگرنه ادمین اصلی و
            # دستیارانِ مجاز هرگز نتوانند حذف سوال/افزودن درس را تمام کنند (حالت‌ها جای دیگری پردازش نمی‌شوند)
            st = self.get_state(uid)
            if not st or st["state"] not in ("upload_quiz", "delete_quiz_pick", "add_subject"):
                return False
            if not self.is_quiz_admin_anywhere(uid):
                return False
            return self._handle_quiz_state_actions(message, st)
        except Exception as e:
            print(f"خطا در handle_quiz_admin_only_state: {e}")
            traceback.print_exc()
            return False

    def _handle_quiz_state_actions(self, message, st):
        try:
            uid = message.from_user.id
            state = st["state"]
            text = self.normalize_text(message.text or "")

            if text == "/cancel":
                self.clear_state(uid)
                self._safe_send(message.chat.id, "✅ لغو شد.", reply_markup=self._quiz_admin_menu(uid) if self.is_quiz_admin_anywhere(uid) else None)
                return True

            if state == "upload_quiz":
                self._safe_reply(message, "❌ لطفاً سوالات را به صورت فایل JSON ارسال کنید.\n\n" + self._quiz_upload_instructions())
                return True

            if state == "delete_quiz_pick":
                ids = [self.safe_int(x.strip()) for x in text.split(",") if x.strip().isdigit()]
                if not ids:
                    self._safe_reply(message, "❌ آیدی عددی معتبر بفرست. برای چند مورد با کاما جدا کن.")
                    return True

                deleted = []
                not_found = []
                not_owner = []
                for qid in ids:
                    row = self.db_exec("SELECT id, added_by FROM quizzes WHERE id=?", (qid,), fetchone=True)
                    if not row:
                        not_found.append(str(qid))
                        continue
                    if not self.is_admin(uid) and int(row["added_by"] or 0) != uid:
                        not_owner.append(str(qid))
                        continue
                    self.db_exec("DELETE FROM quizzes WHERE id=?", (qid,))
                    deleted.append(str(qid))

                self.clear_state(uid)
                msg = []
                if deleted:
                    msg.append(f"✅ سوالات {', '.join(deleted)} حذف شدند.")
                if not_found:
                    msg.append(f"⚠️ سوالات {', '.join(not_found)} پیدا نشدند.")
                if not_owner:
                    msg.append(f"⛔ سوالات {', '.join(not_owner)} مال شما نیستند.")
                self._safe_send(
                    message.chat.id,
                    "\n".join(msg) if msg else "⚠️ هیچ سوالی حذف نشد.",
                    reply_markup=self._quiz_admin_menu(uid) if self.is_quiz_admin_anywhere(uid) else None,
                )
                return True

            if state == "add_subject":
                subject_name = text.strip()
                if not subject_name:
                    self._safe_reply(message, "❌ نام درس را وارد کن.")
                    return True

                existing = self.db_exec("SELECT name FROM subjects WHERE name=?", (subject_name,), fetchone=True)
                if existing:
                    self._safe_reply(message, f"❌ درس {_h(subject_name)} قبلاً ثبت شده است.")
                    return True

                if self.add_subject(subject_name):
                    self.clear_state(uid)
                    self._safe_send(
                        message.chat.id,
                        f"✅ درس {_h(subject_name)} با موفقیت اضافه شد.",
                        reply_markup=self._quiz_admin_menu(uid) if self.is_quiz_admin_anywhere(uid) else None,
                    )
                else:
                    self._safe_reply(message, "❌ خطا در افزودن درس. دوباره تلاش کن.")
                return True

            return False
        except Exception as e:
            print(f"خطا در _handle_quiz_state_actions: {e}")
            traceback.print_exc()
            self._safe_send(message.chat.id, _user_error(e))
            return True

    # ========== پردازش داکیومنت ==========

    def handle_quiz_document(self, message) -> bool:
        try:
            uid = message.from_user.id
            st = self.get_state(uid)
            if not st or st["state"] != "upload_quiz":
                return False
            if not self.is_quiz_admin_anywhere(uid):
                return False

            doc = message.document
            file_name = (doc.file_name or "").lower()
            if not file_name.endswith(".json"):
                self._safe_reply(message, "❌ فقط فایل JSON مجاز است.\n\n" + self._quiz_upload_instructions())
                return True

            try:
                file_info = self.bot.get_file(doc.file_id)
                downloaded = self.bot.download_file(file_info.file_path)
                data = json.loads(downloaded.decode("utf-8"))
                added, subjects = self.add_quiz_items_from_data(data, uid)
                self.clear_state(uid)
                skipped = getattr(self, "last_skipped", [])
                if skipped:
                    lines = [f"• سوال {n}: {why}" for n, why in skipped[:20]]
                    if len(skipped) > 20:
                        lines.append(f"و {len(skipped) - 20} مورد دیگر")
                    self._safe_send(message.chat.id, f"⚠️ {len(skipped)} سوال اضافه نشد:\n" + "\n".join(lines))
                if added:
                    self._safe_send(
                        message.chat.id,
                        f"✅ {added} سوال با موفقیت اضافه شد.\n📚 درس‌های اضافه شده: {_h(', '.join(subjects))}\n\nحالا می‌توانید در گروه با /quiz استفاده کنید.",
                        reply_markup=self._quiz_admin_menu(uid) if self.is_quiz_admin_anywhere(uid) else None,
                    )
                else:
                    self._safe_send(message.chat.id, "⚠️ هیچ سوال معتبری در فایل پیدا نشد.\n\n" + self._quiz_upload_instructions())
            except json.JSONDecodeError as e:
                self._safe_reply(message, f"❌ فایل JSON معتبر نیست.\nخطا: {_h(str(e))}\n\n" + self._quiz_upload_instructions())
            except Exception as e:
                self.clear_state(uid)
                self._safe_reply(message, _user_error(e))
            return True
        except Exception as e:
            print(f"خطا در handle_quiz_document: {e}")
            traceback.print_exc()
            self._safe_reply(message, _user_error(e))
            return True

    # ========== ثبت هندلرها ==========

    def register_handlers(self):
        try:
            self.bot.message_handler(commands=["addquiz"])(self.cmd_add_quiz)
            self.bot.message_handler(commands=["quizlist"])(self.cmd_quiz_list)
            self.bot.message_handler(commands=["delquiz"])(self.cmd_del_quiz)
            self.bot.message_handler(commands=["addsubject"])(self.cmd_add_subject)
            self.bot.message_handler(commands=["delsubject"])(self.cmd_delete_subject)
            self.bot.message_handler(commands=["removequizadmin"])(self.cmd_remove_quiz_admin)
            self.bot.message_handler(commands=["quiz"], chat_types=["group", "supergroup"])(self.cmd_quiz_setup)
            self.bot.message_handler(commands=["quizrandom"], chat_types=["group", "supergroup"])(self.cmd_quiz_random_shortcut)
            self.bot.message_handler(commands=["setquizadmin"], chat_types=["group", "supergroup"])(self.cmd_set_quiz_admin)

            self.bot.callback_query_handler(func=lambda call: call.data.startswith("qzans:"))(self.cb_quiz_answer)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("quiz_subject:"))(self.cb_quiz_subject)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("quiz_subject_page:"))(self.cb_quiz_subject_page)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("quiz_register:"))(self.cb_quiz_register)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("quiz_start_now:"))(self.cb_quiz_start_now)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("quiz_cancel_reg:"))(self.cb_quiz_cancel_reg)
            self.bot.callback_query_handler(func=lambda call: call.data == "quiz_back")(self.cb_quiz_back)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("quizlist:"))(self.cb_quizlist)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("delsubj:"))(self.cb_delsubj)
            self.bot.callback_query_handler(func=lambda call: call.data.startswith("remove_qa:"))(self.cb_remove_qa)
        except Exception as e:
            print(f"خطا در register_handlers: {e}")
            traceback.print_exc()

    # ========== توابع دیتابیس کوییز ==========

    def register_group(self, chat_id: int, chat_title: str, added_by: int):
        try:
            self.db_exec(
                """
                INSERT INTO managed_groups (chat_id, chat_title, added_by, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET chat_title=excluded.chat_title
                """,
                (chat_id, chat_title, added_by, self.dt_str()),
            )
        except Exception as e:
            print(f"خطا در register_group: {e}")
            traceback.print_exc()


# ========== تابع جداول کوییز ==========

def init_quiz_tables(db_exec):
    """ایجاد جداول مورد نیاز سیستم کوییز"""
    try:
        db_exec("""
        CREATE TABLE IF NOT EXISTS quizzes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT DEFAULT 'عمومی',
            question TEXT NOT NULL,
            options TEXT NOT NULL,
            correct_index INTEGER NOT NULL,
            explanation TEXT DEFAULT '',
            added_by INTEGER DEFAULT NULL,
            added_at TEXT DEFAULT ''
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS subjects (
            name TEXT PRIMARY KEY,
            created_at TEXT DEFAULT ''
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS quiz_admins (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            added_by INTEGER DEFAULT NULL,
            added_at TEXT DEFAULT '',
            PRIMARY KEY (chat_id, user_id)
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS quiz_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            created_by INTEGER,
            total_rounds INTEGER NOT NULL,
            current_round INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active',
            subject TEXT DEFAULT NULL,
            created_at TEXT DEFAULT ''
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS quiz_session_users (
            session_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            first_name TEXT DEFAULT '',
            username TEXT DEFAULT '',
            PRIMARY KEY (session_id, user_id)
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS quiz_round_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            round_num INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            question_id INTEGER NOT NULL,
            chat_id INTEGER,
            message_id INTEGER,
            answered INTEGER DEFAULT 0,
            chosen_index INTEGER,
            correct INTEGER,
            answered_at TEXT DEFAULT ''
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS user_quiz_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            session_id INTEGER,
            chat_id INTEGER,
            correct_count INTEGER DEFAULT 0,
            wrong_count INTEGER DEFAULT 0,
            total INTEGER DEFAULT 0,
            created_at TEXT DEFAULT ''
        )
        """)

        db_exec("""
        CREATE TABLE IF NOT EXISTS group_members (
            chat_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            first_name TEXT DEFAULT '',
            username TEXT DEFAULT '',
            last_seen TEXT DEFAULT '',
            PRIMARY KEY (chat_id, user_id)
        )
        """)
    except Exception as e:
        print(f"خطا در ایجاد جداول کوییز: {e}")
        traceback.print_exc()
