<?php

/**
 * config.php
 * 
 * Central configuration file for the Webinar & Digital Product Platform.
 * 
 * PHP 8.3+
 */

declare(strict_types=1);

// فقط این کلیدها از فایل .env خوانده می‌شوند (سایر خط‌های .env عمداً اثری ندارند)
if (is_readable(__DIR__ . '/.env')) {
    foreach (file(__DIR__ . '/.env', FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) ?: [] as $line) {
        if (preg_match('/^\s*(TELEGRAM_BOT|BOT_PAY_SECRET|BOT_PAY_SECRET_OLD)\s*=\s*(.*?)\s*$/', $line, $m) && getenv($m[1]) === false) {
            putenv($m[1] . '=' . trim($m[2], "\"'"));
        }
    }
}

// =============================================================================
// 1. ENVIRONMENT & ERROR REPORTING
// =============================================================================

define('APP_ENV', getenv('APP_ENV') ?: 'production');
define('APP_DEBUG', filter_var(getenv('APP_DEBUG') ?: 'false', FILTER_VALIDATE_BOOLEAN));

if (APP_DEBUG) {
    error_reporting(E_ALL);
    ini_set('display_errors', '1');
    ini_set('display_startup_errors', '1');
} else {
    error_reporting(0);
    ini_set('display_errors', '0');
    ini_set('display_startup_errors', '0');
}

// =============================================================================
// 2. TIMEZONE & LOCALE
// =============================================================================

date_default_timezone_set(getenv('APP_TIMEZONE') ?: 'Asia/Tehran');
setlocale(LC_ALL, 'en_US.UTF-8');

// =============================================================================
// 3. PATHS
// =============================================================================

define('ROOT_PATH', __DIR__ . '/');
define('ASSETS_PATH', ROOT_PATH . 'assets/');
define('VIEWS_PATH', ROOT_PATH . 'views/');
define('UPLOADS_PATH', ROOT_PATH . 'uploads/');
define('BACKUPS_PATH', ROOT_PATH . 'backups/');
define('LOGS_PATH', ROOT_PATH . 'logs/');

// =============================================================================
// 4. URLS
// =============================================================================

define('BASE_URL', getenv('BASE_URL') ?: 'https://studywithmrcreator.ir');
define('ASSETS_URL', BASE_URL . '/assets');
define('UPLOADS_URL', BASE_URL . '/uploads');

// =============================================================================
// 5. DATABASE
// =============================================================================

define('DB_HOST', 'localhost');
define('DB_PORT', 3306);
define('DB_NAME', 'studyph_Swmc');
define('DB_USER', 'studyph_Swmc');
define('DB_PASS', 'xJC28fcs9WfDwzDagrk8');
define('DB_CHARSET', 'utf8mb4');
define('DB_COLLATION', 'utf8mb4_unicode_ci');

define('DB_OPTIONS', [
    PDO::ATTR_ERRMODE            => PDO::ERRMODE_EXCEPTION,
    PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    PDO::ATTR_EMULATE_PREPARES   => false,
    PDO::ATTR_STRINGIFY_FETCHES  => false,
]);

// =============================================================================
// 6. SESSION
// =============================================================================

define('SESSION_NAME', 'webinar_session');
define('SESSION_LIFETIME', 7200);
define('SESSION_COOKIE_HTTPONLY', true);
define('SESSION_COOKIE_SECURE', false);
define('SESSION_COOKIE_PATH', '/');
define('SESSION_COOKIE_SAMESITE', 'Lax');
define('SESSION_SAVE_PATH', __DIR__ . '/sessions');

// =============================================================================
// 7. SECURITY
// =============================================================================

define('CSRF_TOKEN_LENGTH', 32);
define('PASSWORD_ALGO', defined('PASSWORD_ARGON2ID') ? PASSWORD_ARGON2ID : PASSWORD_BCRYPT);
define('PASSWORD_OPTIONS', (PASSWORD_ALGO === PASSWORD_ARGON2ID) ? [
    'memory_cost' => 1 << 17,
    'time_cost'   => 4,
    'threads'     => 2,
] : [
    'cost' => 12,
]);

define('LOGIN_ATTEMPTS_MAX', (int)(getenv('LOGIN_ATTEMPTS_MAX') ?: 5));
define('LOGIN_ATTEMPTS_WINDOW', (int)(getenv('LOGIN_ATTEMPTS_WINDOW') ?: 900));
define('RATE_LIMIT_REQUESTS', (int)(getenv('RATE_LIMIT_REQUESTS') ?: 60));
define('RATE_LIMIT_WINDOW', (int)(getenv('RATE_LIMIT_WINDOW') ?: 60));

// =============================================================================
// 8. UPLOAD LIMITS
// =============================================================================

define('MAX_UPLOAD_SIZE', 200 * 1024 * 1024);
define('MAX_FILE_SIZE_WEBINAR_RECORDING', 500 * 1024 * 1024);
define('MAX_FILE_SIZE_PRODUCT', 100 * 1024 * 1024);
define('MAX_FILE_SIZE_PROFILE_PIC', 5 * 1024 * 1024);

define('ALLOWED_EXTENSIONS', [
    'webinar' => ['mp4', 'mov', 'avi', 'wmv', 'flv', 'webm'],
    // 'product' = فایل جزوه‌ی استاد. طبق درخواست، محدودیتی روی نوع فایل جزوه نیست
    // (مثلاً apkg برای انکی/فلش‌کارت، html، و هر فرمت دیگری هم مجاز است).
    // '*' یعنی «بدون فهرست سفید» — فقط فرمت‌های خطرناک در DANGEROUS_EXTENSIONS رد می‌شوند.
    'product' => ['*'],
    'profile' => ['jpg', 'jpeg', 'png', 'gif', 'webp'],
]);

define('ALLOWED_MIME_TYPES', [
    'webinar' => [
        'video/mp4', 'video/quicktime', 'video/x-msvideo', 'video/x-ms-wmv',
        'video/flv', 'video/webm'
    ],
    // مشابه بالا: هیچ فهرست سفیدی برای MIME جزوه اعمال نمی‌شود.
    'product' => ['*'],
    'profile' => ['image/jpeg', 'image/png', 'image/gif', 'image/webp'],
]);

// پسوندهایی که حتی برای «جزوه» هم هرگز اجازه‌ی آپلود ندارند، چون در صورت اجرا شدن
// روی سرور می‌توانند کل سایت را به خطر بیندازند (اجرای کد دلخواه روی سرور).
// این یک لایه‌ی حفاظتی اضافه بر .htaccess داخل پوشه‌ی uploads است.
define('DANGEROUS_EXTENSIONS', [
    'php', 'php3', 'php4', 'php5', 'php7', 'php8', 'phtml', 'phps', 'pht',
    'exe', 'bat', 'cmd', 'sh', 'bash', 'com', 'msi', 'ps1',
    'cgi', 'pl', 'py', 'rb', 'jar', 'jsp', 'asp', 'aspx',
    'htaccess', 'htpasswd', 'ini', 'so', 'dll',
]);

// =============================================================================
// 9. PAYMENT GATEWAYS
// =============================================================================

define('PAYMENT_GATEWAY', getenv('PAYMENT_GATEWAY') ?: 'saman');
// یوزرنیم ربات اصلی تلگرام، بدون @ (در .env: TELEGRAM_BOT=...)
define('TELEGRAM_BOT', ltrim(trim((string) getenv('TELEGRAM_BOT')), '@'));
// کلید مشترک با ربات برای پرداخت آنلاین (حداقل ۳۲ نویسه؛ خالی = غیرفعال)
define('BOT_PAY_SECRET', trim((string) getenv('BOT_PAY_SECRET')));
// فقط هنگام عوض‌کردن کلید: کلید قبلی تا پایان فاکتورهای باز پذیرفته می‌شود
define('BOT_PAY_SECRET_OLD', trim((string) getenv('BOT_PAY_SECRET_OLD')));
define('SAMAN_VERIFY_URL', getenv('SAMAN_VERIFY_URL') ?: 'https://sep.shaparak.ir/verifyTxnRandomSessionkey/ipg/VerifyTransaction');
define('PAYMENT_CURRENCY', getenv('PAYMENT_CURRENCY') ?: 'IRR');

// ---------- Stripe ----------
define('STRIPE_PUBLISHABLE_KEY', getenv('STRIPE_PUBLISHABLE_KEY') ?: '');
define('STRIPE_SECRET_KEY', getenv('STRIPE_SECRET_KEY') ?: '');
define('STRIPE_WEBHOOK_SECRET', getenv('STRIPE_WEBHOOK_SECRET') ?: '');

// ---------- PayPal ----------
define('PAYPAL_CLIENT_ID', getenv('PAYPAL_CLIENT_ID') ?: '');
define('PAYPAL_SECRET', getenv('PAYPAL_SECRET') ?: '');
define('PAYPAL_ENVIRONMENT', getenv('PAYPAL_ENVIRONMENT') ?: 'sandbox');

// ---------- Saman (SEP) ----------
define('SAMAN_MERCHANT_ID', getenv('SAMAN_MERCHANT_ID') ?: '15669951');
define('SAMAN_API_URL', getenv('SAMAN_API_URL') ?: 'https://sep.shaparak.ir/onlinepg/OnlinePG');
define('SAMAN_PAYMENT_URL', getenv('SAMAN_PAYMENT_URL') ?: 'https://sep.shaparak.ir/OnlinePG/OnlinePG');
define('SAMAN_CURRENCY', getenv('SAMAN_CURRENCY') ?: 'IRR');
define('SAMAN_SANDBOX', filter_var(getenv('SAMAN_SANDBOX') ?: 'false', FILTER_VALIDATE_BOOLEAN));
define('SAMAN_REFUND_USERNAME', getenv('SAMAN_REFUND_USERNAME') ?: '');
define('SAMAN_REFUND_PASSWORD', getenv('SAMAN_REFUND_PASSWORD') ?: '');

// =============================================================================
// 10. SMS.ir (REST API - send/verify)
// =============================================================================
define('SMS_IR_API_KEY', 'YpoJtprxag7wEUqegY5CiDt6lIM1eEJwEwd5aarjRCg42Y9V');
define('SMS_IR_TEMPLATE_ID', 271345);
// شماره خط دیگر نیازی نیست، چون متد send/verify از خطوط خدماتی استفاده می‌کند

// =============================================================================
// 11. EMAIL (SMTP)
// =============================================================================

define('SMTP_HOST', getenv('SMTP_HOST') ?: 'smtp.yourprovider.com');
define('SMTP_PORT', (int)(getenv('SMTP_PORT') ?: 587));
define('SMTP_USERNAME', getenv('SMTP_USERNAME') ?: 'no-reply@yourdomain.com');
define('SMTP_PASSWORD', getenv('SMTP_PASSWORD') ?: '');
define('SMTP_ENCRYPTION', getenv('SMTP_ENCRYPTION') ?: 'tls');
define('EMAIL_FROM', getenv('EMAIL_FROM') ?: 'no-reply@yourdomain.com');
define('EMAIL_FROM_NAME', getenv('EMAIL_FROM_NAME') ?: 'Webinar Platform');

// =============================================================================
// 12. PAGINATION
// =============================================================================

define('ITEMS_PER_PAGE', 20);
define('ADMIN_ITEMS_PER_PAGE', 30);

// =============================================================================
// 13. OTHER
// =============================================================================

define('ACCESS_CODE_LENGTH', 16);
define('ORDER_NUMBER_PREFIX', 'ORD');
define('TICKET_CODE_PREFIX', 'TKT');

// =============================================================================
// 14. LOGGING
// =============================================================================

define('LOG_ERROR_FILE', LOGS_PATH . 'error.log');
define('LOG_SECURITY_FILE', LOGS_PATH . 'security.log');
define('LOG_ACCESS_FILE', LOGS_PATH . 'access.log');

// =============================================================================
// 15. BACKUP
// =============================================================================

define('BACKUP_DB_USER', getenv('BACKUP_DB_USER') ?: DB_USER);
define('BACKUP_DB_PASS', getenv('BACKUP_DB_PASS') ?: DB_PASS);
define('BACKUP_DB_HOST', getenv('BACKUP_DB_HOST') ?: DB_HOST);
define('BACKUP_DB_NAME', getenv('BACKUP_DB_NAME') ?: DB_NAME);
define('BACKUP_KEEP_DAYS', (int)(getenv('BACKUP_KEEP_DAYS') ?: 30));

// =============================================================================
// 16. Ensure required directories exist
// =============================================================================

$requiredDirectories = [
    UPLOADS_PATH,
    BACKUPS_PATH,
    LOGS_PATH,
    VIEWS_PATH,
    UPLOADS_PATH . 'webinars/',
    UPLOADS_PATH . 'products/',
    UPLOADS_PATH . 'profiles/',
    UPLOADS_PATH . 'certificates/',
    UPLOADS_PATH . 'certificate_templates/',
    __DIR__ . '/sessions',
];

$sentinelFile = ROOT_PATH . '.directories_initialized';
if (!file_exists($sentinelFile)) {
    foreach ($requiredDirectories as $dir) {
        if (!is_dir($dir)) {
            @mkdir($dir, 0755, true);
        }
    }
    @touch($sentinelFile);
} else {
    if (random_int(0, 99) === 0) {
        foreach ($requiredDirectories as $dir) {
            if (!is_dir($dir)) {
                @mkdir($dir, 0755, true);
            }
        }
    }
}

// =============================================================================
// 17. Initialise session settings
// =============================================================================

if (session_status() === PHP_SESSION_NONE) {
    ini_set('session.name', SESSION_NAME);
    ini_set('session.cookie_httponly', (string)SESSION_COOKIE_HTTPONLY);
    ini_set('session.cookie_secure', (string)SESSION_COOKIE_SECURE);
    ini_set('session.cookie_path', SESSION_COOKIE_PATH);
    ini_set('session.cookie_samesite', SESSION_COOKIE_SAMESITE);
    ini_set('session.gc_maxlifetime', (string)SESSION_LIFETIME);
    ini_set('session.use_strict_mode', '1');
    
    if (defined('SESSION_SAVE_PATH') && SESSION_SAVE_PATH) {
        $savePath = SESSION_SAVE_PATH;
        if (!is_dir($savePath)) {
            @mkdir($savePath, 0755, true);
        }
        if (is_writable($savePath) || is_dir($savePath)) {
            ini_set('session.save_path', $savePath);
        }
    }
}

// =============================================================================
// End of config.php
// =============================================================================