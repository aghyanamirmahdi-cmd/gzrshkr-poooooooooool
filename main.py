import json
import time
import threading
import random
from telebot import TeleBot, types
import os
from flask import Flask, request
import telebot  # اطمینان از اینکه telebot وارد شده

app = Flask(__name__)
BOT_TOKEN = '8244958889:AAEzNw1VqMLdkttdjhne9RJhaVZtXlpt4tA'
bot = TeleBot(BOT_TOKEN)

# File paths
QUESTIONS_FILE = 'questions.json'
USERS_FILE = 'users.json'


# Load questions from JSON
def load_questions():
    try:
        with open(QUESTIONS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {"lessons": {}}


# Load users data (profiles, scores, etc.)
def load_users():
    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


# Save users data
def save_users(users):
    with open(USERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(users, f, ensure_ascii=False, indent=4)


questions_data = load_questions()
users_data = load_users()

# Game states
user_states = {}  # {user_id: {...}}

# Leaderboard (global scores)
leaderboard = {}  # {user_id: total_score}


# Helper to update leaderboard
def update_leaderboard(user_id, score):
    if user_id not in leaderboard:
        leaderboard[user_id] = 0
    leaderboard[user_id] += score
    # Sort leaderboard
    global_leaderboard = sorted(leaderboard.items(), key=lambda x: x[1], reverse=True)


# Get username or ID for display
def get_user_display(user_id):
    return users_data.get(str(user_id), {}).get('username', f'User {user_id}')


# Start command
@bot.message_handler(commands=['start'])
def start(message):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add('شروع مسابقه', 'پروفایل', 'لیدربورد')
    bot.send_message(message.chat.id, 'سلام! به ربات آزمون خوش آمدید. گزینه مورد نظر را انتخاب کنید.', reply_markup=markup)


# Handle text messages
@bot.message_handler(func=lambda message: True)
def handle_text(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = message.text

    if text == 'شروع مسابقه':
        select_mode(message)
    elif text == 'پروفایل':
        show_profile(message)
    elif text == 'لیدربورد':
        show_leaderboard(message)
    else:
        # Handle answers if in quiz
        if user_id in user_states and user_states[user_id].get('state') == 'quiz':
            check_answer(message)


# Select game mode
def select_mode(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton('تکی (Solo)', callback_data='mode_solo'))
    markup.add(types.InlineKeyboardButton('با دوست (Duo in PV)', callback_data='mode_duo'))
    markup.add(types.InlineKeyboardButton('گروهی (Group)', callback_data='mode_group'))
    bot.send_message(message.chat.id, 'حالت بازی را انتخاب کنید:', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('mode_'))
def handle_mode(call):
    user_id = call.from_user.id
    mode = call.data.split('_')[1]
    user_states[user_id] = {'state': 'select_lesson', 'mode': mode}
    if mode == 'group' and call.message.chat.type not in ['group', 'supergroup']:
        bot.answer_callback_query(call.id, 'برای حالت گروهی، این دستور را در گروه اجرا کنید.')
        return
    select_lesson(call.message)


# Select lesson
def select_lesson(message):
    lessons = list(questions_data['lessons'].keys())
    if not lessons:
        bot.send_message(message.chat.id, 'هیچ درسی موجود نیست.')
        return
    markup = types.InlineKeyboardMarkup()
    for lesson in lessons:
        markup.add(types.InlineKeyboardButton(lesson, callback_data=f'lesson_{lesson}'))
    bot.send_message(message.chat.id, 'درس را انتخاب کنید:', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('lesson_'))
def handle_lesson(call):
    user_id = call.from_user.id
    lesson = call.data.split('_')[1]
    if user_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: وضعیت کاربر یافت نشد. لطفاً دوباره شروع کنید.')
        return
    user_states[user_id]['lesson'] = lesson
    user_states[user_id]['state'] = 'select_difficulty'
    select_difficulty(call.message)


# Select difficulty
def select_difficulty(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("رسولیان", callback_data='diff_easy'))
    markup.add(types.InlineKeyboardButton("سلیمی", callback_data='diff_medium'))
    markup.add(types.InlineKeyboardButton('نوروزیان', callback_data='diff_hard'))
    bot.send_message(message.chat.id, 'درجه سختی را انتخاب کنید:', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('diff_'))
def handle_difficulty(call):
    user_id = call.from_user.id
    difficulty = call.data.split('_')[1]
    if user_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: وضعیت کاربر یافت نشد. لطفاً دوباره شروع کنید /start ')
        return
    user_states[user_id]['difficulty'] = difficulty
    user_states[user_id]['state'] = 'select_num'
    select_num_questions(call.message)


# Select number of questions
def select_num_questions(message):
    markup = types.InlineKeyboardMarkup()
    for num in [5, 10, 15, 20]:
        markup.add(types.InlineKeyboardButton(str(num), callback_data=f'num_{num}'))
    bot.send_message(message.chat.id, 'تعداد سوالات را انتخاب کنید:', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('num_'))
def handle_num(call):
    user_id = call.from_user.id
    num = int(call.data.split('_')[1])
    if user_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: وضعیت کاربر یافت نشد. لطفاً دوباره شروع کنید.')
        return

    user_states[user_id]['num_questions'] = num

    # مرحله بعد: انتخاب تایمر با دکمه
    markup = types.InlineKeyboardMarkup()
    for sec in [10, 20, 30, 45, 60]:
        markup.add(types.InlineKeyboardButton(f"{sec} ثانیه", callback_data=f'question_timer_{sec}'))
    bot.edit_message_text("⏳ مدت زمان هر سوال را انتخاب کنید:", call.message.chat.id, call.message.message_id, reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('question_timer_'))
def handle_timer(call):
    user_id = call.from_user.id
    seconds = int(call.data.split('_')[-1])
    if user_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: وضعیت کاربر یافت نشد. لطفاً دوباره شروع کنید.')
        return

    user_states[user_id]['question_timer'] = seconds

    # حالا آزمون را شروع کن
    start_quiz(call.message, user_id)
# Start the quiz
def start_quiz(message, user_id):
    if user_id not in user_states:
        bot.send_message(message.chat.id, 'خطا: وضعیت آزمون یافت نشد. لطفاً دوباره شروع کنید.')
        return

    state = user_states[user_id]
    lesson = state['lesson']
    difficulty = state['difficulty']
    num = state['num_questions']
    mode = state['mode']

    available_questions = questions_data['lessons'].get(lesson, {}).get(difficulty, [])
    if len(available_questions) < num:
        bot.send_message(message.chat.id, 'سوالات کافی موجود نیست.')
        del user_states[user_id]
        return

    state['questions'] = random.sample(available_questions, num)
    state['current_question'] = 0
    state['score'] = 0
    state['user_answers'] = []
    state['state'] = 'quiz'

    if mode == 'duo':
        bot.send_message(message.chat.id, 'آیدی دوست خود را وارد کنید (مثل @username):')
        state['state'] = 'waiting_opponent'
        return
    elif mode == 'group':
        state['group_id'] = message.chat.id

    ask_question(message.chat.id, user_id)


# Waiting for opponent in duo
@bot.message_handler(func=lambda m: m.from_user.id in user_states and user_states[m.from_user.id].get('state') == 'waiting_opponent')
def set_opponent(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    if user_id not in user_states:
        bot.send_message(chat_id, 'خطا: وضعیت آزمون یافت نشد. لطفاً دوباره شروع کنید.')
        return

    opponent_username = message.text.strip().strip('@').lower()  # Normalize input

    # Find opponent ID
    opponent_id = None
    for uid, data in users_data.items():
        stored_username = data.get('username', '').strip().strip('@').lower()
        if stored_username == opponent_username:
            opponent_id = uid
            break

    if not opponent_id:
        bot.send_message(chat_id, f'کاربر @{opponent_username} یافت نشد. لطفاً آیدی معتبر وارد کنید.')
        return
    if opponent_id == str(user_id):
        bot.send_message(chat_id, 'نمی‌توانید خودتان را دعوت کنید!')
        return
    if int(opponent_id) in user_states:
        bot.send_message(chat_id, 'این کاربر در حال حاضر در آزمون دیگری است.')
        return

    user_states[user_id]['opponent'] = int(opponent_id)
    user_states[user_id]['state'] = 'waiting_accept'

    # Initialize opponent state
    user_states[int(opponent_id)] = {
        'state': 'waiting_accept',
        'mode': 'duo',
        'opponent': user_id,
        'lesson': user_states[user_id]['lesson'],
        'difficulty': user_states[user_id]['difficulty'],
        'num_questions': user_states[user_id]['num_questions']
    }

    try:
        bot.send_message(
            int(opponent_id),
            f'دوست شما {get_user_display(user_id)} شما را به دوئل دعوت کرده است. برای پذیرش، روی دکمه زیر کلیک کنید:',
            reply_markup=types.InlineKeyboardMarkup().add(
                types.InlineKeyboardButton('پذیرش دعوت', callback_data=f'accept_duo_{user_id}')
            )
        )
        bot.send_message(chat_id, f'دعوت برای @{opponent_username} ارسال شد. منتظر پذیرش باشید.')
    except Exception as e:
        bot.send_message(chat_id, f'خطا در ارسال دعوت به @{opponent_username}. ممکن است ربات توسط کاربر بلاک شده باشد یا آیدی نامعتبر باشد.')
        del user_states[user_id]
        del user_states[int(opponent_id)]
        return


# Accept duo via callback
@bot.callback_query_handler(func=lambda call: call.data.startswith('accept_duo_'))
def accept_duo(call):
    user_id = call.from_user.id
    inviter_id = int(call.data.split('_')[2])

    if user_id not in user_states or user_states[user_id].get('state') != 'waiting_accept':
        bot.answer_callback_query(call.id, 'خطا: دعوت معتبر نیست یا قبلاً پاسخ داده شده.')
        return
    if inviter_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: دعوت‌کننده دیگر در دسترس نیست.')
        del user_states[user_id]
        return

    # Initialize quiz for both
    for uid in [inviter_id, user_id]:
        state = user_states[uid]
        available_questions = questions_data['lessons'].get(state['lesson'], {}).get(state['difficulty'], [])
        state['questions'] = random.sample(available_questions, state['num_questions'])
        state['current_question'] = 0
        state['score'] = 0
        state['user_answers'] = []
        state['state'] = 'quiz'

    bot.send_message(inviter_id, 'دوست شما دعوت را پذیرفت. آزمون شروع می‌شود!')
    bot.send_message(user_id, 'شما دعوت را پذیرفتید. آزمون شروع می‌شود!')
    bot.answer_callback_query(call.id, 'دعوت پذیرفته شد!')

    ask_question(inviter_id, inviter_id)
    ask_question(user_id, user_id)


# Ask question with timer
def ask_question(chat_id, user_id):
    if user_id not in user_states:
        bot.send_message(chat_id, 'خطا: وضعیت آزمون یافت نشد. لطفاً دوباره شروع کنید.')
        return

    state = user_states[user_id]
    if 'current_question' not in state or state['current_question'] >= state['num_questions']:
        end_quiz(chat_id, user_id)
        return

    q = state['questions'][state['current_question']]
    markup = types.InlineKeyboardMarkup()
    for opt in q['options']:
        markup.add(types.InlineKeyboardButton(opt, callback_data=f'ans_{opt}'))

    bot.send_message(chat_id, f"سوال {state['current_question'] + 1}: {q['question']}", reply_markup=markup)

    # Timer: 30 seconds per question
    def timeout():
        if user_id in user_states and 'current_question' in user_states[user_id]:
            state = user_states[user_id]
            if state['current_question'] < state['num_questions']:
                bot.send_message(chat_id, 'زمان تمام شد! جواب درست: ' + q['answer'])
                state['user_answers'].append('زمان تمام شد')
                state['current_question'] += 1
                ask_question(chat_id, user_id)
        else:
            bot.send_message(chat_id, 'آزمون به پایان رسیده یا وضعیت نامعتبر است.')

    # Cancel previous timer if exists
    if 'timer' in state and state['timer'] is not None:
        state['timer'].cancel()
    seconds = state.get("question_timer", 30)
    state['timer'] = threading.Timer(seconds, timeout)
    state['timer'].start()


@bot.callback_query_handler(func=lambda call: call.data.startswith('ans_'))
def handle_answer(call):
    user_id = call.from_user.id
    if user_id not in user_states or user_states[user_id].get('state') != 'quiz':
        return
    state = user_states[user_id]

    # Cancel timer
    if 'question_timer' in state and state['question_timer'] is not None:
        state['question_timer'].cancel()

    ans = call.data.split('_', 1)[1]
    state['user_answers'].append(ans)  # Store user's answer

    q = state['questions'][state['current_question']]
    if ans == q['answer']:
        state['score'] += 1
        bot.answer_callback_query(call.id, 'درست!')
    else:
        bot.answer_callback_query(call.id, f'غلط! جواب درست: {q["answer"]}')

    state['current_question'] += 1
    ask_question(call.message.chat.id, user_id)


# End quiz
def end_quiz(chat_id, user_id):
    state = user_states[user_id]
    score = state['score']
    bot.send_message(chat_id, f'آزمون تمام شد! امتیاز شما: {score}/{state["num_questions"]}')

    # Send answer sheet
    answer_sheet = 'پاسخنامه:\n\n'
    for i, q in enumerate(state['questions']):
        user_ans = state['user_answers'][i] if i < len(state['user_answers']) else 'پاسخ نداده'
        correct_ans = q['answer']
        explanation = q.get('explanation', 'توضیحی موجود نیست')  # فرض توضیح در JSON
        answer_sheet += f'سوال {i + 1}: {q["question"]}\n'
        answer_sheet += f'جواب شما: {user_ans}\n'
        answer_sheet += f'جواب درست: {correct_ans}\n'
        answer_sheet += f'توضیح: {explanation}\n\n'

    bot.send_message(chat_id, answer_sheet)

    update_leaderboard(user_id, score)

    # Save profile
    str_id = str(user_id)
    if str_id not in users_data:
        username = bot.get_chat_member(chat_id, user_id).user.username or 'unknown'
        users_data[str_id] = {'username': '@' + username, 'scores': []}
    users_data[str_id]['scores'].append(score)
    save_users(users_data)

    # For duo/group: compare scores - simplified
    if state.get('mode') == 'duo' and state.get('opponent'):
        opp_score = user_states.get(state['opponent'], {}).get('score', 0)
        bot.send_message(chat_id, f'امتیاز حریف: {opp_score}')
    elif state.get('mode') == 'group':
        # Group: announce in group
        bot.send_message(state['group_id'], f'{get_user_display(user_id)} امتیاز {score} گرفت!')

    del user_states[user_id]


# Show profile
def show_profile(message):
    user_id = message.from_user.id
    str_id = str(user_id)
    if str_id not in users_data:
        bot.send_message(message.chat.id, 'پروفایلی موجود نیست. اول بازی کنید.')
        return
    data = users_data[str_id]
    scores = data.get('scores', [])
    avg = sum(scores) / len(scores) if scores else 0
    bot.send_message(message.chat.id,
                     f'پروفایل:\nنام: {data["username"]}\nامتیاز کل: {leaderboard.get(user_id, 0)}\nمیانگین: {avg:.2f}\nتعداد بازی‌ها: {len(scores)}')


# Show leaderboard
def show_leaderboard(message):
    top = sorted(leaderboard.items(), key=lambda x: x[1], reverse=True)[:10]
    text = 'لیدربورد:\n'
    for i, (uid, score) in enumerate(top, 1):
        text += f'{i}. {get_user_display(uid)}: {score}\n'
    bot.send_message(message.chat.id, text)


@app.route("/")
def home():
    return "OK", 200


def polling():
    bot.infinity_polling()


if __name__ == '__main__':
    threading.Thread(target=polling).start()
    port = int(os.environ.get('PORT', 10000))
    app.run(host="0.0.0.0", port=port)
    #return {}

# Save users data
def save_users(users):
    with open(USERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(users, f, ensure_ascii=False, indent=4)

questions_data = load_questions()
users_data = load_users()

# Game states
user_states = {}  # {user_id: {'state': 'mode', 'lesson': '', 'difficulty': '', 'num_questions': 0, 'current_question': 0, 'score': 0, 'questions': [], 'user_answers': [], 'timer': None, 'opponent': None, 'group_id': None}}

# Leaderboard (global scores)
leaderboard = {}  # {user_id: total_score}

# Helper to update leaderboard
def update_leaderboard(user_id, score):
    if user_id not in leaderboard:
        leaderboard[user_id] = 0
    leaderboard[user_id] += score
    # Sort leaderboard
    global_leaderboard = sorted(leaderboard.items(), key=lambda x: x[1], reverse=True)

# Get username or ID for display
def get_user_display(user_id):
    return users_data.get(str(user_id), {}).get('username', f'User {user_id}')

# Start command
@bot.message_handler(commands=['start'])
def start(message):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add('شروع مسابقه', 'پروفایل', 'لیدربورد')
    bot.send_message(message.chat.id, 'سلام! به ربات آزمون خوش آمدید. گزینه مورد نظر را انتخاب کنید.', reply_markup=markup)

# Handle text messages
@bot.message_handler(func=lambda message: True)
def handle_text(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = message.text

    if text == 'شروع مسابقه':
        select_mode(message)
    elif text == 'پروفایل':
        show_profile(message)
    elif text == 'لیدربورد':
        show_leaderboard(message)
    else:
        # Handle answers if in quiz
        if user_id in user_states and user_states[user_id]['state'] == 'quiz':
            check_answer(message)

# Select game mode
def select_mode(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton('تکی (Solo)', callback_data='mode_solo'))
    markup.add(types.InlineKeyboardButton('با دوست (Duo in PV)', callback_data='mode_duo'))
    markup.add(types.InlineKeyboardButton('گروهی (Group)', callback_data='mode_group'))
    bot.send_message(message.chat.id, 'حالت بازی را انتخاب کنید:', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('mode_'))
def handle_mode(call):
    user_id = call.from_user.id
    mode = call.data.split('_')[1]
    user_states[user_id] = {'state': 'select_lesson', 'mode': mode}
    if mode == 'group' and call.message.chat.type != 'group':
        bot.answer_callback_query(call.id, 'برای حالت گروهی، این دستور را در گروه اجرا کنید.')
        return
    select_lesson(call.message)

# Select lesson
def select_lesson(message):
    lessons = list(questions_data['lessons'].keys())
    if not lessons:
        bot.send_message(message.chat.id, 'هیچ درسی موجود نیست.')
        return
    markup = types.InlineKeyboardMarkup()
    for lesson in lessons:
        markup.add(types.InlineKeyboardButton(lesson, callback_data=f'lesson_{lesson}'))
    bot.send_message(message.chat.id, 'درس را انتخاب کنید:', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('lesson_'))
def handle_lesson(call):
    user_id = call.from_user.id
    lesson = call.data.split('_')[1]
    user_states[user_id]['lesson'] = lesson
    user_states[user_id]['state'] = 'select_difficulty'
    select_difficulty(call.message)

# Select difficulty
def select_difficulty(message):
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("رسولیان", callback_data='diff_easy'))
    markup.add(types.InlineKeyboardButton("سلیمی", callback_data='diff_medium'))
    markup.add(types.InlineKeyboardButton("نوروزیان", callback_data='diff_hard'))
    bot.send_message(message.chat.id, 'درجه سختی را انتخاب کنید:', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('diff_'))
def handle_difficulty(call):
    user_id = call.from_user.id
    difficulty = call.data.split('_')[1]
    user_states[user_id]['difficulty'] = difficulty
    user_states[user_id]['state'] = 'select_num'
    select_num_questions(call.message)

# Select number of questions
def select_num_questions(message):
    markup = types.InlineKeyboardMarkup()
    for num in [5, 10, 15, 20]:
        markup.add(types.InlineKeyboardButton(str(num), callback_data=f'num_{num}'))
    bot.send_message(message.chat.id, 'تعداد سوالات را انتخاب کنید:', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('num_'))
def handle_num(call):
    user_id = call.from_user.id
    num = int(call.data.split('_')[1])
    user_states[user_id]['num_questions'] = num
    markup = types.InlineKeyboardMarkup()
    for sec in [10, 20, 30, 45, 60]:
        markup.add(types.InlineKeyboardButton(f"{sec} ثانیه", callback_data=f'group_timer_{sec}'))
    bot.edit_message_text("⏳ مدت زمان هر سوال را انتخاب کنید:", call.message_chat_id, call.message.message_id, reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('group_timer_'))
def handle_group_timer(call):
    user_id = call.from_user.id
    seconds = int(call.data.split('_')[-1])
    if user_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: وضعیت گروه یافت نشد. دوباره شروع کنید.')
        return
    user_states[user_id]['question_timer'] = seconds

    # حالا آزمون گروهی شروع میشه
    start_quiz(call.message, user_id)


# Start the quiz
def start_quiz(message, user_id):
    if user_id not in user_states:
        bot.send_message(message.chat.id, 'خطا: وضعیت آزمون یافت نشد. لطفاً دوباره شروع کنید.')
        return

    state = user_states[user_id]
    lesson = state['lesson']
    difficulty = state['difficulty']
    num = state['num_questions']
    mode = state['mode']

    available_questions = questions_data['lessons'].get(lesson, {}).get(difficulty, [])
    if len(available_questions) < num:
        bot.send_message(message.chat.id, 'سوالات کافی موجود نیست.')
        del user_states[user_id]
        return

    state['questions'] = random.sample(available_questions, num)
    state['current_question'] = 0
    state['score'] = 0
    state['user_answers'] = []
    state['state'] = 'quiz'

    if mode == 'duo':
        bot.send_message(message.chat.id, 'آیدی دوست خود را وارد کنید (مثل @username):')
        state['state'] = 'waiting_opponent'
        return
    elif mode == 'group':
        state['group_id'] = message.chat.id

    ask_question(message.chat.id, user_id)

# Waiting for opponent in duo
# Waiting for opponent in duo
@bot.message_handler(func=lambda m: m.from_user.id in user_states and user_states[m.from_user.id]['state'] == 'waiting_opponent')
def set_opponent(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    print(f"[DEBUG] set_opponent called for user_id: {user_id}, chat_id: {chat_id}, message: {message.text}")

    if user_id not in user_states:
        bot.send_message(chat_id, 'خطا: وضعیت آزمون یافت نشد. لطفاً دوباره شروع کنید.')
        print(f"[DEBUG] user_id {user_id} not in user_states")
        return

    opponent_username = message.text.strip().strip('@').lower()  # Normalize input
    print(f"[DEBUG] Normalized opponent username: {opponent_username}")

    # Debug: Print users_data to check available usernames
    print(f"[DEBUG] users_data: {users_data}")

    # Find opponent ID
    opponent_id = None
    for uid, data in users_data.items():
        stored_username = data.get('username', '').strip().strip('@').lower()
        if stored_username == opponent_username:
            opponent_id = uid
            break

    if not opponent_id:
        bot.send_message(chat_id, f'کاربر @{opponent_username} یافت نشد. لطفاً آیدی معتبر وارد کنید.')
        print(f"[DEBUG] Opponent username {opponent_username} not found in users_data")
        return
    if opponent_id == str(user_id):
        bot.send_message(chat_id, 'نمی‌توانید خودتان را دعوت کنید!')
        print(f"[DEBUG] User tried to invite themselves: {user_id}")
        return
    if int(opponent_id) in user_states:
        bot.send_message(chat_id, 'این کاربر در حال حاضر در آزمون دیگری است.')
        print(f"[DEBUG] Opponent {opponent_id} is already in user_states")
        return

    user_states[user_id]['opponent'] = int(opponent_id)
    user_states[user_id]['state'] = 'waiting_accept'
    print(f"[DEBUG] Opponent {opponent_id} set for user {user_id}, state changed to waiting_accept")

    # Initialize opponent state
    user_states[int(opponent_id)] = {
        'state': 'waiting_accept',
        'mode': 'duo',
        'opponent': user_id,
        'lesson': user_states[user_id]['lesson'],
        'difficulty': user_states[user_id]['difficulty'],
        'num_questions': user_states[user_id]['num_questions']
    }
    print(f"[DEBUG] Opponent state initialized: {user_states[int(opponent_id)]}")

    try:
        bot.send_message(
            opponent_id,
            f'دوست شما {get_user_display(user_id)} شما را به دوئل دعوت کرده است. برای پذیرش، روی دکمه زیر کلیک کنید:',
            reply_markup=types.InlineKeyboardMarkup().add(
                types.InlineKeyboardButton('پذیرش دعوت', callback_data=f'accept_duo_{user_id}')
            )
        )
        bot.send_message(chat_id, f'دعوت برای @{opponent_username} ارسال شد. منتظر پذیرش باشید.')
        print(f"[DEBUG] Invitation sent to opponent_id: {opponent_id}")
    except Exception as e:
        bot.send_message(chat_id, f'خطا در ارسال دعوت به @{opponent_username}. ممکن است ربات توسط کاربر بلاک شده باشد یا آیدی نامعتبر باشد.')
        print(f"[DEBUG] Error sending invitation to {opponent_id}: {str(e)}")
        del user_states[user_id]
        del user_states[int(opponent_id)]
        return



# Accept duo via callback
@bot.callback_query_handler(func=lambda call: call.data.startswith('accept_duo_'))
def accept_duo(call):
    user_id = call.from_user.id
    inviter_id = int(call.data.split('_')[2])

    if user_id not in user_states or user_states[user_id]['state'] != 'waiting_accept':
        bot.answer_callback_query(call.id, 'خطا: دعوت معتبر نیست یا قبلاً پاسخ داده شده.')
        return
    if inviter_id not in user_states:
        bot.answer_callback_query(call.id, 'خطا: دعوت‌کننده دیگر در دسترس نیست.')
        del user_states[user_id]
        return

    # Initialize quiz for both
    for uid in [inviter_id, user_id]:
        state = user_states[uid]
        available_questions = questions_data['lessons'].get(state['lesson'], {}).get(state['difficulty'], [])
        state['questions'] = random.sample(available_questions, state['num_questions'])
        state['current_question'] = 0
        state['score'] = 0
        state['user_answers'] = []
        state['state'] = 'quiz'

    bot.send_message(inviter_id, 'دوست شما دعوت را پذیرفت. آزمون شروع می‌شود!')
    bot.send_message(user_id, 'شما دعوت را پذیرفتید. آزمون شروع می‌شود!')
    bot.answer_callback_query(call.id, 'دعوت پذیرفته شد!')

    ask_question(inviter_id, inviter_id)
    ask_question(user_id, user_id)

# Ask question with timer
def ask_question(chat_id, user_id):
    if user_id not in user_states:
        bot.send_message(chat_id, 'خطا: وضعیت آزمون یافت نشد. لطفاً دوباره شروع کنید.')
        return

    state = user_states[user_id]
    if 'current_question' not in state or state['current_question'] >= state['num_questions']:
        end_quiz(chat_id, user_id)
        return

    q = state['questions'][state['current_question']]
    markup = types.InlineKeyboardMarkup()
    for opt in q['options']:
        markup.add(types.InlineKeyboardButton(opt, callback_data=f'ans_{opt}'))

    msg = bot.send_message(chat_id, f"سوال {state['current_question']+1}: {q['question']}", reply_markup=markup)

    # Timer: 30 seconds per question
    def timeout():
        if user_id in user_states and 'current_question' in user_states[user_id]:
            state = user_states[user_id]
            if state['current_question'] < state['num_questions']:
                bot.send_message(chat_id, 'زمان تمام شد! جواب درست: ' + q['answer'])
                state['user_answers'].append('زمان تمام شد')
                state['current_question'] += 1
                ask_question(chat_id, user_id)
        else:
            bot.send_message(chat_id, 'آزمون به پایان رسیده یا وضعیت نامعتبر است.')
    seconds = state.get("question_timer",30)
    state['timer'] = threading.Timer(seconds, timeout)
    state['timer'].start()

@bot.callback_query_handler(func=lambda call: call.data.startswith('ans_'))
def handle_answer(call):
    user_id = call.from_user.id
    if user_id not in user_states or user_states[user_id]['state'] != 'quiz':
        return
    state = user_states[user_id]
    state['timer'].cancel()  # Cancel timer

    ans = call.data.split('_')[1]
    state['user_answers'].append(ans)  # New: store user's answer

    q = state['questions'][state['current_question']]
    if ans == q['answer']:
        state['score'] += 1
        bot.answer_callback_query(call.id, 'درست!')
    else:
        bot.answer_callback_query(call.id, f'غلط! جواب درست: {q["answer"]}')

    state['current_question'] += 1
    ask_question(call.message.chat.id, user_id)

# End quiz
def end_quiz(chat_id, user_id):
    state = user_states[user_id]
    score = state['score']
    bot.send_message(chat_id, f'آزمون تمام شد! امتیاز شما: {score}/{state["num_questions"]}')

    # New: Send answer sheet
    answer_sheet = 'پاسخنامه:\n\n'
    for i, q in enumerate(state['questions']):
        user_ans = state['user_answers'][i] if i < len(state['user_answers']) else 'پاسخ نداده'
        correct_ans = q['answer']
        explanation = q.get('explanation', 'توضیحی موجود نیست')  # Assume explanation in JSON
        answer_sheet += f'سوال {i+1}: {q["question"]}\n'
        answer_sheet += f'جواب شما: {user_ans}\n'
        answer_sheet += f'جواب درست: {correct_ans}\n'
        answer_sheet += f'توضیح: {explanation}\n\n'

    bot.send_message(chat_id, answer_sheet)

    update_leaderboard(user_id, score)

    # Save profile
    str_id = str(user_id)
    if str_id not in users_data:
        users_data[str_id] = {'username': '@' + (bot.get_chat_member(chat_id, user_id).user.username or 'unknown'), 'scores': []}
    users_data[str_id]['scores'].append(score)
    save_users(users_data)

    # For duo/group: compare scores - simplified
    if state['mode'] == 'duo' and state['opponent']:
        opp_score = user_states.get(state['opponent'], {}).get('score', 0)
        bot.send_message(chat_id, f'امتیاز حریف: {opp_score}')
    elif state['mode'] == 'group':
        # Group: announce in group
        bot.send_message(state['group_id'], f'{get_user_display(user_id)} امتیاز {score} گرفت!')

    del user_states[user_id]

# Show profile
def show_profile(message):
    user_id = message.from_user.id
    str_id = str(user_id)
    if str_id not in users_data:
        bot.send_message(message.chat.id, 'پروفایلی موجود نیست. اول بازی کنید.')
        return
    data = users_data[str_id]
    scores = data['scores']
    avg = sum(scores) / len(scores) if scores else 0
    bot.send_message(message.chat.id, f'پروفایل:\nنام: {data["username"]}\nامتیاز کل: {leaderboard.get(user_id, 0)}\nمیانگین: {avg:.2f}\nتعداد بازی‌ها: {len(scores)}')

# Show leaderboard
def show_leaderboard(message):
    top = sorted(leaderboard.items(), key=lambda x: x[1], reverse=True)[:10]
    text = 'لیدربورد:\n'
    for i, (uid, score) in enumerate(top, 1):
        text += f'{i}. {get_user_display(uid)}: {score}\n'
    bot.send_message(message.chat.id, text)
if __name__ == '__main__':
    pass
@app.route("/")
def home():
    return "OK", 200

def polling():
    bot.infinity_polling()


    # اجرای polling در یک thread جدا
    threading.Thread(target=polling).start()
