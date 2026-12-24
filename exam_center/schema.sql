-- =====================================================================
-- اسکیمای «مرکز آزمون» — SQLite (هم‌سازگار با دیتابیس فعلی ربات)
-- اجرای چندباره بی‌خطر است (IF NOT EXISTS).
-- نکته PostgreSQL: INTEGER PRIMARY KEY AUTOINCREMENT → BIGSERIAL PRIMARY KEY
--                  و CHECK ها بدون تغییر کار می‌کنند.
-- =====================================================================

-- ۱) بانک سوال
CREATE TABLE IF NOT EXISTS questions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id   TEXT    NOT NULL UNIQUE,          -- شناسه پایدار فایل، مثل G14-C01-001 (برای upsert)
    subject       TEXT    NOT NULL DEFAULT 'physiology',
    book          TEXT    NOT NULL DEFAULT '',
    chapter_no    INTEGER NOT NULL,                 -- شماره فصل گایتون
    chapter_title TEXT    NOT NULL DEFAULT '',
    topic         TEXT    NOT NULL DEFAULT '',
    difficulty    INTEGER NOT NULL DEFAULT 2 CHECK (difficulty BETWEEN 1 AND 3),  -- ۱ آسان ۲ متوسط ۳ سخت
    text          TEXT    NOT NULL,
    option_1      TEXT    NOT NULL,
    option_2      TEXT    NOT NULL,
    option_3      TEXT    NOT NULL,
    option_4      TEXT    NOT NULL,
    correct_index INTEGER NOT NULL CHECK (correct_index BETWEEN 0 AND 3),         -- ۰ تا ۳
    explanation   TEXT    NOT NULL DEFAULT '',
    tags          TEXT    NOT NULL DEFAULT '',      -- با کاما جدا می‌شود
    text_hash     TEXT    NOT NULL DEFAULT '',      -- هش متن سوال برای تشخیص تکراری
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    INTEGER NOT NULL DEFAULT 0,
    updated_at    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_questions_filter ON questions (is_active, chapter_no, difficulty);
CREATE INDEX IF NOT EXISTS idx_questions_hash   ON questions (text_hash);

-- ۲) قالب‌های آزمون (آزمون‌های آماده‌ی لیست)
CREATE TABLE IF NOT EXISTS exams (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    slug           TEXT    NOT NULL UNIQUE,         -- مثل ch04-20
    title          TEXT    NOT NULL,
    description    TEXT    NOT NULL DEFAULT '',
    chapter_no     INTEGER,                         -- NULL = همه‌ی فصل‌ها (جامع)
    question_count INTEGER NOT NULL CHECK (question_count BETWEEN 1 AND 150),
    duration_sec   INTEGER NOT NULL CHECK (duration_sec BETWEEN 60 AND 14400),
    difficulty     INTEGER,                         -- NULL = ترکیبی
    is_active      INTEGER NOT NULL DEFAULT 1,
    sort_order     INTEGER NOT NULL DEFAULT 100,
    created_at     INTEGER NOT NULL DEFAULT 0
);

-- ۳) تلاش‌های آزمون (هر بار شرکت کاربر)
CREATE TABLE IF NOT EXISTS attempts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    exam_id         INTEGER,                        -- NULL برای آزمون دلخواه
    title           TEXT    NOT NULL DEFAULT '',
    chapter_no      INTEGER,
    total_questions INTEGER NOT NULL,
    duration_sec    INTEGER NOT NULL,
    started_at      INTEGER NOT NULL,               -- epoch ثانیه (ساعت سرور)
    deadline_at     INTEGER NOT NULL,               -- started_at + duration_sec
    finished_at     INTEGER,
    status          TEXT    NOT NULL DEFAULT 'in_progress'
                    CHECK (status IN ('in_progress','submitted','expired')),
    correct_count   INTEGER NOT NULL DEFAULT 0,
    wrong_count     INTEGER NOT NULL DEFAULT 0,
    blank_count     INTEGER NOT NULL DEFAULT 0,
    score_percent   REAL    NOT NULL DEFAULT 0,     -- با نمره‌ی منفی اگر فعال باشد
    time_spent_sec  INTEGER NOT NULL DEFAULT 0,
    coins_awarded   INTEGER NOT NULL DEFAULT 0,
    post_done       INTEGER NOT NULL DEFAULT 0,     -- اثرات جانبی (آمار/پیام) یک‌بار انجام شده؟
    is_practice     INTEGER NOT NULL DEFAULT 0,     -- حالت تمرینی (پاسخ فوری، بدون سکه)
    negative_marking INTEGER NOT NULL DEFAULT 0,    -- نمره‌ی منفی برای همین تلاش
    FOREIGN KEY (exam_id) REFERENCES exams(id)
);
CREATE INDEX IF NOT EXISTS idx_attempts_user   ON attempts (user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_attempts_status ON attempts (user_id, status);

-- ۴) پاسخ‌های هر تلاش (ردیف‌ها هنگام شروع ساخته می‌شوند تا ترتیب سوال و گزینه‌ها ثابت بماند)
CREATE TABLE IF NOT EXISTS attempt_answers (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id     INTEGER NOT NULL,
    question_id    INTEGER NOT NULL,
    position       INTEGER NOT NULL,                -- ترتیب نمایش (۰..n-1)
    option_order   TEXT    NOT NULL,                -- JSON مثل [2,0,3,1]: گزینه‌ی نمایشی i = گزینه‌ی اصلی perm[i]
    selected_index INTEGER CHECK (selected_index IS NULL OR selected_index BETWEEN 0 AND 3), -- اندیس نمایشی
    is_marked      INTEGER NOT NULL DEFAULT 0,
    is_correct     INTEGER,                         -- بعد از تصحیح پر می‌شود
    answered_at    INTEGER,
    UNIQUE (attempt_id, question_id),
    FOREIGN KEY (attempt_id)  REFERENCES attempts(id)  ON DELETE CASCADE,
    FOREIGN KEY (question_id) REFERENCES questions(id)
);
CREATE INDEX IF NOT EXISTS idx_aa_attempt ON attempt_answers (attempt_id, position);

-- ۵) آمار و سکه‌ی مرکز آزمون (ربات فعلی مفهوم «سکه» ندارد؛ این جدول آن را نگه می‌دارد)
CREATE TABLE IF NOT EXISTS exam_user_stats (
    user_id          INTEGER PRIMARY KEY,
    coins            INTEGER NOT NULL DEFAULT 0,
    total_attempts   INTEGER NOT NULL DEFAULT 0,
    total_questions  INTEGER NOT NULL DEFAULT 0,
    total_correct    INTEGER NOT NULL DEFAULT 0,
    best_percent     REAL    NOT NULL DEFAULT 0,
    last_attempt_at  INTEGER
);

-- تاریخچه‌ی سکه (هر تغییر موجودی یک ردیف؛ منطق در coins.py)
CREATE TABLE IF NOT EXISTS coin_tx (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    amount        INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    kind          TEXT    NOT NULL DEFAULT '',
    ref           TEXT    NOT NULL DEFAULT '',
    created_at    TEXT    NOT NULL DEFAULT '',
    by_admin      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_coin_tx_user ON coin_tx (user_id, id);

-- گزارش اشکال سوال (هر کاربر برای هر سوال یک گزارش)
CREATE TABLE IF NOT EXISTS question_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    reason      TEXT    NOT NULL,
    created_at  INTEGER NOT NULL,
    UNIQUE (question_id, user_id)
);

-- لغو آزمون‌ها (خود آزمون پاک می‌شود؛ این فقط برای سقف روزانه است)
CREATE TABLE IF NOT EXISTS exam_cancels (
    user_id     INTEGER NOT NULL,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cancels_user ON exam_cancels (user_id, created_at);

-- سوال‌های ثابت «آزمون جامع»
CREATE TABLE IF NOT EXISTS exam_questions (
    exam_id     INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    position    INTEGER NOT NULL,
    PRIMARY KEY (exam_id, question_id)
);

-- سوال‌هایی که ادمین از داخل ربات حذف کرده (حذف نرم؛ خود ردیف می‌ماند)
CREATE TABLE IF NOT EXISTS deleted_questions (
    question_id INTEGER PRIMARY KEY,
    was_active  INTEGER NOT NULL DEFAULT 1,
    deleted_at  INTEGER NOT NULL
);

-- نتیجه‌هایی که از سایت آمده‌اند (برای ثبت دقیقاً یک‌بار)
CREATE TABLE IF NOT EXISTS site_attempts (
    uuid        TEXT PRIMARY KEY,
    attempt_id  INTEGER NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_error_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  INTEGER NOT NULL,
    tag         TEXT NOT NULL,
    message     TEXT NOT NULL
);

-- تنظیمات مدیریتی مرکز آزمون (بسته بودن، فصل‌های پنهان)
CREATE TABLE IF NOT EXISTS exam_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
