# quiz_bot_full.py
import os
import asyncio
import json
import random
import logging
from datetime import datetime
from typing import Dict, List

import aiosqlite
from telegram import (
    InlineKeyboardButton, InlineKeyboardMarkup, Update, Chat
)
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder, CommandHandler, CallbackQueryHandler,
    ContextTypes, MessageHandler, filters
)

# ---------- تنظیمات لاگ ----------
#logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
#logger = logging.getLogger(__name__)

# ---------- توکن (همون توکنی که قبلاً گذاشتی — من دست نزدم) ----------
# اگر توکنت رو در فایل اصلی داشتی، نگهش دار. مثال پایین اگر None باشه، خطا میده.
BOT_TOKEN = os.getenv("BOT_TOKEN") or "8244958889:AAEzNw1VqMLdkttdjhne9RJhaVZtXlpt4tA"  # <-- تو خواستی دست نزنم

# ---------- فایل سوالات (در صورت نبودن از لیست داخلی استفاده می‌شود) ----------
QUESTIONS_FILE = "questions.json"
QUESTIONS = [
    # چند سوال نمونه؛ کاربر می‌تونه questions.json بسازه و جایگزین کنه
    {"subject": "general", "difficulty": "easy", "q": "پایتخت ایران کجاست؟", "choices": ["تهران", "اصفهان", "مشهد", "شیراز"], "answer_index": 0, "tip": "پایتخت ایران تهران است."},
    {"subject": "math", "difficulty": "easy", "q": "2 + 2 چند می‌شود؟", "choices": ["3", "4", "5", "6"], "answer_index": 1, "tip": "جمع ساده."},
    {"subject": "general", "difficulty": "medium", "q": "رنگ آسمان چیست؟", "choices": ["سبز", "قرمز", "آبی", "زرد"], "answer_index": 2, "tip": "آسمان در روز آبی دیده می‌شود."},
    {"subject": "math", "difficulty": "medium", "q": "مقدار π تقریبا چند است؟", "choices": ["3.14", "2.17", "1.62", "4.13"], "answer_index": 0, "tip": "عدد پی تقریباً 3.14 است."},
    {"subject": "general", "difficulty": "hard", "q": "چه کسی نظریه نسبیت را مطرح کرد؟", "choices": ["نیوتون", "انیشتین", "گالیله", "فارادی"], "answer_index": 1, "tip": "اینشتین فیزیکدان معروف."},
    {"subject": "math", "difficulty": "hard", "q": "ریشه دوم 256 چند است؟", "choices": ["12", "14", "16", "18"], "answer_index": 2, "tip": "16 × 16 = 256."},
]

# ---------- دیتابیس ----------
DB_FILE = "quiz_async.db"

async def init_db():
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS results (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                total_score INTEGER DEFAULT 0,
                games_played INTEGER DEFAULT 0,
                last_play TIMESTAMP
            )
        """)
        await db.commit()

# ---------- بارگذاری سوالات از فایل (اختیاری) ----------
async def load_questions_file():
    global QUESTIONS
    if os.path.exists(QUESTIONS_FILE):
        try:
            with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and data:
                    QUESTIONS = data
                    logger.info(f"Loaded {len(QUESTIONS)} questions from {QUESTIONS_FILE}")
        except Exception as e:
            logger.exception("Failed to load questions.json, using built-in questions.")

# ---------- کمک‌ها و پیام‌ها ----------
CORRECT_RESPONSES = ["آفرین ✅", "درست جواب دادی 🎉", "عالی👌"]
WRONG_RESPONSES = ["متاسفانه اشتباه ❌", "نیم‌نگاه کن و دوباره تلاش کن 🔁", "اشتباه بود — نکته: {tip}"]

def pick_correct_text():
    return random.choice(CORRECT_RESPONSES)

def pick_wrong_text(tip=""):
    return random.choice(WRONG_RESPONSES).format(tip=tip)

# ---------- فیلتر سوالات ----------
def get_filtered_questions(subject: str, difficulty: str, n: int):
    filtered = [q for q in QUESTIONS if (subject == "any" or q.get("subject") == subject) and (difficulty == "any" or q.get("difficulty") == difficulty)]
    if not filtered:
        return []
    if len(filtered) < n:
        filtered = filtered * ((n // len(filtered)) + 1)
    return random.sample(filtered, n) if len(filtered) >= n else filtered[:n]

# ---------- وضعیت‌ها ----------
# user state persisted in memory + DB for private quizzes
# group games in memory only (transient) keyed by chat_id
user_states: Dict[int, dict] = {}   # optional cache for quick access (kept in memory)
group_games: Dict[int, dict] = {}   # chat_id -> game state

# ---------- کیبوردها (شیشه‌ای) ----------
def menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("▶️ شروع آزمون", callback_data="menu_start_quiz")],
        [InlineKeyboardButton("📊 پروفایل من", callback_data="menu_profile"),
         InlineKeyboardButton("📋 لیدربرد", callback_data="menu_leaderboard")],
        [InlineKeyboardButton("ℹ️ راهنما", callback_data="menu_help")]
    ])

def subject_keyboard(selected=None):
    subjects = sorted(list({q.get("subject","any") for q in QUESTIONS}))
    subjects = ["any"] + [s for s in subjects if s!="any"]
    rows = []
    for i in range(0, len(subjects), 2):
        row = []
        for s in subjects[i:i+2]:
            label = f"✅ {s}" if s == selected else s
            row.append(InlineKeyboardButton(label, callback_data=f"set_subject:{s}"))
        rows.append(row)
    return InlineKeyboardMarkup(rows)

def difficulty_keyboard(selected=None):
    diffs = ["any", "easy", "medium", "hard"]
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"✅ {d}" if d==selected else d, callback_data=f"set_difficulty:{d}") for d in diffs]])

def num_questions_keyboard(selected=None):
    options = [3,5,7,10]
    rows = []
    for i in range(0, len(options), 3):
        row = []
        for n in options[i:i+3]:
            label = f"✅ {n}" if n==selected else str(n)
            row.append(InlineKeyboardButton(label, callback_data=f"set_num:{n}"))
        rows.append(row)
    rows.append([InlineKeyboardButton("تایید و ادامه", callback_data="settings_to_time")])
    return InlineKeyboardMarkup(rows)

def time_keyboard(selected=None):
    opts = [10,20,30,45]
    row = [InlineKeyboardButton(f"✅ {t}s" if t==selected else f"{t}s", callback_data=f"set_time:{t}") for t in opts]
    row.append(InlineKeyboardButton("شروع آزمون", callback_data="final_start_quiz"))
    return InlineKeyboardMarkup([row])

def private_choices_keyboard(q_idx, q):
    buttons = [[InlineKeyboardButton(choice, callback_data=f"p_answer:{q_idx}:{i}")] for i, choice in enumerate(q["choices"])]
    buttons.append([InlineKeyboardButton("بازی دوباره", callback_data="private_play_again")])
    return InlineKeyboardMarkup(buttons)

def group_question_keyboard(q_idx, q):
    # one row with choices (works for group; each user presses and we check by user id)
    row = [InlineKeyboardButton(choice, callback_data=f"g_answer:{q_idx}:{i}") for i, choice in enumerate(q["choices"])]
    return InlineKeyboardMarkup([row])

def group_join_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔵 پیوستن", callback_data="g_join")],
        [InlineKeyboardButton("▶️ شروع (برای میزبان)", callback_data="g_start")]
    ])




# دیکشنری حافظه موقت برای جواب‌ها
review_answers = {}  # user_id -> list of {question, user_answer, correct_answer, tip}

# کیبورد دکمه مشاهده جواب‌ها
def review_button_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📝 مشاهده جواب‌ها", callback_data="show_review")]
    ])

# وقتی آزمون تموم شد و پیام پایان میفرستی، باید این دکمه رو بذاری:
async def send_quiz_finished_message(user_id: int, score: int, total: int, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(user_id,
        f"🎉 آزمون تمام شد! امتیاز شما: {score}/{total}",
        reply_markup=review_button_keyboard()
    )

# هندلر دکمه مشاهده جواب‌ها
async def review_button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    answers = review_answers.get(user_id)
    if not answers:
        await query.edit_message_text("⏳ مدت نگهداری جواب‌ها تمام شده و از حافظه ربات پاک شده است.")
        return

    text = "📝 جواب‌های آزمون:\n\n"
    for i, item in enumerate(answers, 1):
        text += (f"{i}. سوال: {item['question']}\n"
                 f"پاسخ شما: {item['user_answer']}\n"
                 f"جواب درست: {item['correct_answer']}\n"
                 f"نکته: {item['tip']}\n\n")
    await query.edit_message_text(text)

# تابع ذخیره جواب‌ها بعد هر سوال (در جای مناسب، مثلاً بعد پاسخ کاربر)
def save_user_answer(user_id, question_text, user_choice_text, correct_answer_text, tip):
    # اگر کاربر قبلاً جواب داشت، به لیست اضافه می‌کنیم
    if user_id not in review_answers:
        review_answers[user_id] = []
    review_answers[user_id].append({
        "question": question_text,
        "user_answer": user_choice_text,
        "correct_answer": correct_answer_text,
        "tip": tip
    })
    # زمان پاکسازی جواب‌ها بعد 12 ساعت (43200 ثانیه)
    asyncio.create_task(clear_answers_after_delay(user_id, 43200))

# تابع حذف جواب‌ها بعد ۱۲ ساعت
async def clear_answers_after_delay(user_id, delay_seconds):
    await asyncio.sleep(delay_seconds)
    review_answers.pop(user_id, None)

# مثال در جای مناسب (مثل بعد پاسخ دادن در private_answer_callback):
# بعد از تشخیص درست یا غلط، اینو صدا بزن:
# save_user_answer(user.id, question_text, user_answer_text, correct_answer_text, tip)
















# ---------- ذخیره/بروزرسانی پروفایل ----------

# ---------- ذخیره/بروزرسانی پروفایل ----------
async def add_result_to_db(user_id: int, username: str, add_score: int):
    async with aiosqlite.connect(DB_FILE) as db:
        async with db.execute("SELECT total_score, games_played FROM results WHERE user_id=?", (user_id,)) as cur:
            row = await cur.fetchone()
        if row:
            total, games = row
            total += add_score
            games += 1
            await db.execute("UPDATE results SET total_score=?, games_played=?, username=?, last_play=CURRENT_TIMESTAMP WHERE user_id=?", (total, games, username, user_id))
        else:
            await db.execute("INSERT INTO results(user_id, username, total_score, games_played, last_play) VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP)", (user_id, username, add_score))
        await db.commit()

async def get_leaderboard_top(n=10):
    async with aiosqlite.connect(DB_FILE) as db:
        async with db.execute("SELECT username, total_score FROM results ORDER BY total_score DESC LIMIT ?", (n,)) as cur:
            rows = await cur.fetchall()
    return rows

async def get_profile(user_id: int):
    async with aiosqlite.connect(DB_FILE) as db:
        async with db.execute("SELECT username, total_score, games_played, last_play FROM results WHERE user_id=?", (user_id,)) as cur:
            row = await cur.fetchone()
    return row

# ---------- هندلر پروفایل ----------
async def profile_callback(update, context):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    profile = await get_profile(user_id)

    if profile is None:
        text = "⚠️ پروفایل شما یافت نشد. لطفا حداقل یک بازی انجام دهید."
    else:
        username, total_score, games_played, last_play = profile
        text = (f"📊 پروفایل شما:\n\n"
                f"👤 نام کاربری: {username}\n"
                f"🏆 امتیاز کل: {total_score}\n"
                f"🎮 تعداد بازی‌ها: {games_played}\n"
                f"🕒 آخرین بازی: {last_play}")

    await query.edit_message_text(text)

# ---------- هندلر لیدربرد ----------
async def leaderboard_callback(update, context):
    query = update.callback_query
    await query.answer()

    top_players = await get_leaderboard_top(10)

    if not top_players:
        text = "⚠️ هیچ امتیازی ثبت نشده است."
    else:
        text = "🏆 جدول لیدربرد:\n\n"
        for i, (username, score) in enumerate(top_players, 1):
            text += f"{i}. {username} — {score} امتیاز\n"

    await query.edit_message_text(text)

# ---------- فرمان‌ها ----------
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user
    if chat.type in (Chat.GROUP, Chat.SUPERGROUP):
        # In group: show instructions and "start group quiz" button
        await update.message.reply_text(
            "سلام گروهی! برای آغاز بازی گروهی دکمه «شروع آزمون گروهی» را بزنید.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🎲 شروع آزمون گروهی", callback_data="menu_start_group")]])
        )
    else:
        # private
        # initialize temporary in-memory user state (not persisted here; stored in DB via add_result_to_db later)
        user_states[user.id] = {
            "in_quiz": False,
            "quiz_settings": {"subject":"any","difficulty":"any","num_questions":3,"time_per_question":30},
            "filtered_questions": [],
            "index": 0,
            "score": 0,
            "answered_current_q": False
        }
        await update.message.reply_text("سلام! من ربات آزمون هستم. از منو استفاده کن:", reply_markup=menu_keyboard())

# ---------- Group flow handlers ----------
async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles menu buttons both in private and group (menu_* callbacks)."""
    query = update.callback_query
    await query.answer()
    data = query.data
    user = query.from_user
    chat = query.message.chat

    if data == "menu_start_quiz":
        # private start settings flow
        # load or ensure user state
        user_states[user.id] = user_states.get(user.id, {
            "in_quiz": False,
            "quiz_settings": {"subject":"any","difficulty":"any","num_questions":3,"time_per_question":30},
            "filtered_questions": [],
            "index": 0,
            "score": 0,
            "answered_current_q": False
        })
        # ask subject
        await query.edit_message_text("مرحله ۱: درس را انتخاب کنید:", reply_markup=subject_keyboard(user_states[user.id]["quiz_settings"]["subject"]))
    elif data == "menu_profile":
        # show profile
        prof = await get_profile(user.id)
        if prof:
            username, total_score, games_played, last_play = prof[0], prof[1], prof[2], prof[3]
            text = f"پروفایل {username}:\nامتیاز کل: {total_score}\nتعداد بازی‌ها: {games_played}\nآخرین بازی: {last_play}"
        else:
            text = "پروفایلی وجود ندارد — هنوز بازی نکردی."
        await query.edit_message_text(text, reply_markup=menu_keyboard())
    elif data == "menu_leaderboard":
        rows = await get_leaderboard_top()
        if not rows:
            await query.edit_message_text("هنوز امتیازی ثبت نشده.", reply_markup=menu_keyboard())
            return
        text = "🏆 لیدربرد:\n"
        for i, (username, score) in enumerate(rows, 1):
            text += f"{i}. {username}: {score}\n"
        await query.edit_message_text(text, reply_markup=menu_keyboard())
    elif data == "menu_help":
        text = ("دستور‌ها:\n"
                "• در پی‌وی: از دکمه‌ها برای تنظیم و شروع مسابقه استفاده کن.\n"
                "• در گروه: از دکمه شروع گروهی استفاده کن، دوستات join کنن و بعد میزبان start بزنه.")
        await query.edit_message_text(text, reply_markup=menu_keyboard())
    elif data == "menu_start_group":
        # group flow: create pending game state for this chat
        chat_id = chat.id
        # create or reset group state
        group_games[chat_id] = {
            "host_id": user.id,
            "players": set([user.id]),
            "scores": {},   # user_id -> score
            "settings": {"subject":"any","difficulty":"any","num_questions":5,"time_per_question":20},
            "filtered_questions": [],
            "index": 0,
            "question_active": False,
            "answered_users": set()
        }
        # reply with join/start buttons and brief instructions
        await query.edit_message_text("آزمون گروهی آماده است — دیگران برای پیوستن دکمه پیوستن را بزنند. میزبان (کسی که ایجاد کرد) دکمه شروع را می‌زند.", reply_markup=group_join_keyboard())
    else:
        await query.answer("Unknown menu action.")

# join group
async def group_join_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    chat = query.message.chat
    user = query.from_user
    chat_id = chat.id

    state = group_games.get(chat_id)
    if not state:
        await query.edit_message_text("بازی وجود ندارد — ابتدا دکمه شروع گروهی را بزنید.", reply_markup=None)
        return

    if data == "g_join":
        state["players"].add(user.id)
        await query.answer("شما پیوستید ✅")
        # update message to show count
        await query.edit_message_text(f"بازیکنان حاضر: {len(state['players'])}\nمیزبان: {state['host_id']}\nوقتی آماده‌اید میزبان دکمه شروع را بزند.", reply_markup=group_join_keyboard())
    elif data == "g_start":
        # only host can start
        if user.id != state["host_id"]:
            await query.answer("فقط میزبان می‌تواند شروع کند.", show_alert=True)
            return
        # prepare questions
        s = state["settings"]
        filtered = get_filtered_questions(s["subject"], s["difficulty"], s["num_questions"])
        if not filtered:
            await query.edit_message_text("سوال مناسبی پیدا نشد — ابتدا تنظیمات را تغییر دهید.", reply_markup=group_join_keyboard())
            return
        state["filtered_questions"] = filtered
        state["index"] = 0
        state["scores"] = {uid:0 for uid in state["players"]}
        state["question_active"] = False
        state["answered_users"] = set()
        await query.edit_message_text("بازی گروهی شروع شد! سوال اول در پیام بعدی ارسال می‌شود.", reply_markup=None)
        # send first question in group
        await send_group_question(chat_id, context)

# send question to group
async def send_group_question(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    state = group_games.get(chat_id)
    if not state:
        return
    idx = state["index"]
    questions = state["filtered_questions"]
    if idx >= len(questions):
        # finish game
        # compose scoreboard
        scores = state["scores"]
        text = "🏁 بازی تمام شد!\nنتایج:\n"
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        for i, (uid, sc) in enumerate(ranked, 1):
            # try to get name
            try:
                member = await context.bot.get_chat_member(chat_id, uid)
                name = member.user.first_name
            except Exception:
                name = str(uid)
            text += f"{i}. {name}: {sc}\n"
            # save to DB cumulative
            await add_result_to_db(uid, name, sc)
        # clear group state
        del group_games[chat_id]
        await context.bot.send_message(chat_id, text)
        return

    q = questions[idx]
    state["question_active"] = True
    state["answered_users"] = set()
    keyboard = group_question_keyboard(idx, q)
    # append join/cancel small buttons row? in group we just want choices.
    try:
        await context.bot.send_message(chat_id, f"❓ سوال {idx+1}:\n\n{q['q']}\n⏳ شما {state['settings']['time_per_question']} ثانیه وقت دارید.", reply_markup=keyboard)
    except Exception as e:
        logger.exception("Failed to send group question: %s", e)
        state["question_active"] = False
        return
    # schedule timeout
    asyncio.create_task(group_question_timeout(chat_id, state['settings']['time_per_question'], context))

async def group_question_timeout(chat_id: int, wait_time: int, context: ContextTypes.DEFAULT_TYPE):
    await asyncio.sleep(wait_time)
    state = group_games.get(chat_id)
    if not state:
        return
    if state["question_active"]:
        # reveal correct answer
        q_idx = state["index"]
        q = state["filtered_questions"][q_idx]
        correct_txt = q["choices"][q["answer_index"]]
        await context.bot.send_message(chat_id, f"⏰ زمان تمامشد. جواب صحیح: {correct_txt}")
        state["question_active"] = False
        state["index"] += 1
        # small pause then next question
        await asyncio.sleep(1)
        await send_group_question(chat_id, context)

# group answer handler
async def group_answer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    chat = query.message.chat
    user = query.from_user
    chat_id = chat.id

    if not data.startswith("g_answer:"):
        return
    parts = data.split(":")
    if len(parts) != 3:
        return
    q_idx = int(parts[1])
    choice = int(parts[2])

    state = group_games.get(chat_id)
    if not state or not state.get("question_active"):
        await query.answer("سوال فعال نیست.", show_alert=True)
        return

    # if user already answered this question
    if user.id in state["answered_users"]:
        await query.answer("شما قبلا برای این سوال پاسخ دادید.", show_alert=True)
        return

    # ensure q_idx matches current
    if q_idx != state["index"]:
        await query.answer("این سوال فعال نیست.", show_alert=True)
        return

    q = state["filtered_questions"][q_idx]
    correct = q["answer_index"]
    if choice == correct:
        state["scores"].setdefault(user.id, 0)
        state["scores"][user.id] += 1
        text = pick_correct_text()
    else:
        text = pick_wrong_text(q.get("tip",""))
    state["answered_users"].add(user.id)
    await query.answer(text)

    # If all players answered, move to next question early
    if state["answered_users"] >= state["players"]:
        # end current question
        state["question_active"] = False
        state["index"] += 1
        await send_group_question(chat_id, context)

# ---------- Private (one-on-one) quiz flow ----------
# Settings via inline buttons, then questions delivered privately

async def private_settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user = query.from_user

    # ensure user state exists
    st = user_states.get(user.id)
    if not st:
        user_states[user.id] = {
            "in_quiz": False,
            "quiz_settings": {"subject":"any","difficulty":"any","num_questions":3,"time_per_question":30},
            "filtered_questions": [], "index":0, "score":0, "answered_current_q":False
        }
        st = user_states[user.id]

    if data.startswith("set_subject:"):
        subj = data.split(":",1)[1]
        st["quiz_settings"]["subject"] = subj
        await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text="مرحله ۲: سختی را انتخاب کنید:", reply_markup=difficulty_keyboard(st["quiz_settings"]["difficulty"]))
    elif data.startswith("set_difficulty:"):
        diff = data.split(":",1)[1]
        st["quiz_settings"]["difficulty"] = diff
        await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text="مرحله ۳: تعداد سوال را انتخاب کنید:", reply_markup=num_questions_keyboard(st["quiz_settings"]["num_questions"]))
    elif data.startswith("set_num:"):
        n = int(data.split(":",1)[1])
        st["quiz_settings"]["num_questions"] = n
        await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text=f"تعداد {n} انتخاب شد. تایید کنید یا تغییر دهید.", reply_markup=num_questions_keyboard(n))
    elif data == "settings_to_time":
        await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text="مرحله ۴: زمان هر سوال را انتخاب کنید:", reply_markup=time_keyboard(st["quiz_settings"]["time_per_question"]))
    elif data.startswith("set_time:"):
        t = int(data.split(":",1)[1])
        st["quiz_settings"]["time_per_question"] = t
        await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text=f"زمان {t} ثانیه انتخاب شد. برای شروع بازی دکمه را بزنید.", reply_markup=time_keyboard(t))
    elif data == "final_start_quiz":
        # prepare questions and start
        s = st["quiz_settings"]
        filtered = get_filtered_questions(s["subject"], s["difficulty"], s["num_questions"])
        if not filtered:
            await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text="سوالی یافت نشد — دوباره تنظیم کن.", reply_markup=menu_keyboard())
            return
        st["filtered_questions"] = filtered
        st["index"] = 0
        st["score"] = 0
        st["in_quiz"] = True
        st["answered_current_q"] = False
        await context.bot.edit_message_text(chat_id=user.id, message_id=query.message.message_id, text="آزمون شروع شد. سوال اول ارسال می‌شود...", reply_markup=None)
        await send_private_question(user.id, context)
    elif data == "private_play_again":
        # quick play again using previous settings
        s = st.get("quiz_settings", {"subject":"any","difficulty":"any","num_questions":3,"time_per_question":30})
        filtered = get_filtered_questions(s["subject"], s["difficulty"], s["num_questions"])
        st["filtered_questions"] = filtered
        st["index"] = 0
        st["score"] = 0
        st["in_quiz"] = True
        st["answered_current_q"] = False
        await context.bot.send_message(user.id, "شروع بازی دوباره...", reply_markup=None)
        await send_private_question(user.id, context)
    else:
        await query.answer("دستور ناشناخته")
async def send_private_question(user_id: int, context: ContextTypes.DEFAULT_TYPE):
    st = user_states.get(user_id)
    if not st or not st.get("in_quiz"):
        return
    idx = st["index"]
    questions = st["filtered_questions"]
    if idx >= len(questions):
        # پایان آزمون
        # لغو تایمر قبلی اگر وجود داشت
        if st.get("current_timeout_task"):
            st["current_timeout_task"].cancel()
            st["current_timeout_task"] = None
        # ارسال نتیجه و ادامه ...
        # (همان کد قبلی)
        # ...
        st["in_quiz"] = False
        return

    q = questions[idx]
    st["answered_current_q"] = False
    keyboard = private_choices_keyboard(idx, q)
    await context.bot.send_message(user_id, f"❓ سوال {idx + 1}:\n\n{q['q']}", reply_markup=keyboard)

    # لغو تایمر قبلی اگر هنوز فعال است
    prev_task = st.get("current_timeout_task")
    if prev_task and not prev_task.done():
        prev_task.cancel()

    # شروع تایمر سوال جدید و ذخیره Task
    task = asyncio.create_task(private_question_timeout(user_id, st["quiz_settings"]["time_per_question"], context))
    st["current_timeout_task"] = task
async def private_question_timeout(user_id:int, wait_time:int, context: ContextTypes.DEFAULT_TYPE):
    try:
        await asyncio.sleep(wait_time)
    except asyncio.CancelledError:
        # تایمر لغو شده، کاری انجام نمی‌دهیم
        return

    st = user_states.get(user_id)
    if not st or not st.get("in_quiz"):
        return
    if not st.get("answered_current_q"):
        await context.bot.send_message(user_id, "⏰ زمان سوال به پایان رسید.")
        st["answered_current_q"] = True
        st["index"] += 1
        await send_private_question(user_id, context)
      #################################################
async def private_answer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user = query.from_user

    if not data.startswith("p_answer:"):
        return

    try:
        _, q_idx_str, choice_str = data.split(":")
        q_idx = int(q_idx_str)
        choice = int(choice_str)
    except Exception:
        await query.answer("داده نامعتبر است.", show_alert=True)
        return

    st = user_states.get(user.id)
    if not st or not st.get("in_quiz"):
        await query.answer("ابتدا /start را بزنید.", show_alert=True)
        return

    if st.get("answered_current_q"):
        await query.answer("شما قبلاً به این سوال پاسخ دادید.", show_alert=True)
        return

    if q_idx != st["index"]:
        await query.answer("این سوال فعال نیست.", show_alert=True)
        return

    q = st["filtered_questions"][q_idx]
    correct = q["answer_index"]
    user_choice_text = q["choices"][choice]
    correct_answer_text = q["choices"][correct]
    tip = q.get("tip", "")

    if choice == correct:
        st["score"] += 1
        await query.answer(pick_correct_text())
    else:
        await query.answer(pick_wrong_text(tip))

    # ذخیره پاسخ برای مرور بعدی
    save_user_answer(user.id, q["q"], user_choice_text, correct_answer_text, tip)

    st["answered_current_q"] = True
    st["index"] += 1

    # لغو تایمر فعلی چون جواب داده شد
    task = st.get("current_timeout_task")
    if task and not task.done():
        task.cancel()

    # چک کردن پایان آزمون
    if st["index"] >= len(st["filtered_questions"]):
        score = st["score"]
        total = len(st["filtered_questions"])
        await context.bot.send_message(user.id, f"🎉 آزمون تمام شد! امتیاز شما: {score}/{total}", reply_markup=menu_keyboard())

        answers = review_answers.get(user.id)
        if not answers:
            await context.bot.send_message(user.id, "⚠️ جواب‌های آزمون یافت نشد.")
        else:
            # تقسیم متن جواب‌ها به بخش‌های کوچکتر (حداکثر 4000 کاراکتر)
            text_chunks = []
            chunk = ""
            for i, item in enumerate(answers, 1):
                part = (f"{i}. سوال: {item['question']}\n"
                        f"پاسخ شما: {item['user_answer']}\n"
                        f"جواب درست: {item['correct_answer']}\n"
                        f"نکته: {item['tip']}\n\n")
                if len(chunk) + len(part) > 4000:
                    text_chunks.append(chunk)
                    chunk = part
                else:
                    chunk += part
            if chunk:
                text_chunks.append(chunk)

            for chunk_text in text_chunks:
                await context.bot.send_message(user.id, chunk_text)

        review_answers.pop(user.id, None)
        st["in_quiz"] = False
        st["current_timeout_task"] = None

    else:
        await asyncio.sleep(0.5)
        await send_private_question(user.id, context)
  
 
        #############################################################
async def on_unknown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # catch other text in private
    if update.effective_chat.type == Chat.PRIVATE:
        await update.message.reply_text("از منو استفاده کن یا /start بزن.", reply_markup=menu_keyboard())

# ---------- ساخت اپ ----------
def build_app():
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # start works in both private and group
    app.add_handler(CommandHandler("start", start_cmd, filters=filters.ALL))

    # menu handlers
    app.add_handler(CallbackQueryHandler(menu_callback, pattern="^menu_.*"))
    # group join/start handlers
    app.add_handler(CallbackQueryHandler(group_join_start_callback, pattern="^g_.*"))
    app.add_handler(CallbackQueryHandler(group_answer_callback, pattern="^g_answer:"))
    # private settings & finish
    app.add_handler(CallbackQueryHandler(private_settings_callback, pattern="^(set_|settings_to_time|final_start_quiz|private_play_again|set_time:|set_num:)"))
    app.add_handler(CallbackQueryHandler(private_answer_callback, pattern="^p_answer:"))
    # cancel in private
    app.add_handler(CallbackQueryHandler(lambda u,c: asyncio.create_task(cancel_private(u,c)), pattern="^cancel_quiz$"))


    app.add_handler(CallbackQueryHandler(profile_callback, pattern="^profile$"))
    app.add_handler(CallbackQueryHandler(leaderboard_callback, pattern="^leaderboard$"))

    # helper unknown text
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_unknown))

    return app

# cancel helper (used for menu cancel)
async def cancel_private(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # used in case of cancel callbacks (kept simple)
    try:
        query = update.callback_query
        await query.answer()
        user = query.from_user
        if user.id in user_states:
            user_states.pop(user.id, None)
        await query.edit_message_text("آزمون لغو شد. /start را بزنید برای ادامه.")
    except Exception:
        pass

# ---------- main ----------
async def main():
    await init_db()
    await load_questions_file()
    app = build_app()
    logger.info("Bot is starting...")
    await app.run_polling()

if __name__ == "__main__":
    import nest_asyncio
    nest_asyncio.apply()
    import asyncio
    asyncio.run(main())



