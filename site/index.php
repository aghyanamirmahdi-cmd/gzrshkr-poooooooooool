<?php

/**
 * index.php
 *
 * Front controller and bootstrap for the SWMC Study With Mr Creator platform.
 * PHP 8.3+
 */

declare(strict_types=1);

// =============================================================================
// 1. LOAD CONFIGURATION
// =============================================================================

require_once __DIR__ . '/config.php';

// =============================================================================
// 2. ERROR HANDLING
// =============================================================================

if (APP_DEBUG) {
    error_reporting(E_ALL);
    ini_set('display_errors', '1');
    ini_set('display_startup_errors', '1');
    
    set_error_handler(function ($errno, $errstr, $errfile, $errline) {
        if (!(error_reporting() & $errno)) {
            return false;
        }
        throw new ErrorException($errstr, 0, $errno, $errfile, $errline);
    });
} else {
    error_reporting(0);
    ini_set('display_errors', '0');
}

set_exception_handler(function (Throwable $exception) {
    $logEntry = date('Y-m-d H:i:s') . ' [FATAL] ' . get_class($exception) . ': ' . $exception->getMessage() .
                ' in ' . $exception->getFile() . ':' . $exception->getLine() . "\n" .
                $exception->getTraceAsString() . "\n";
    
    $logFile = defined('LOG_ERROR_FILE') ? LOG_ERROR_FILE : '';
    if ($logFile && is_dir(dirname($logFile)) && is_writable(dirname($logFile))) {
        @file_put_contents($logFile, $logEntry, FILE_APPEND | LOCK_EX);
    } else {
        error_log($logEntry);
    }

    if (APP_DEBUG) {
        http_response_code(500);
        echo '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><title>Application Error</title>';
        echo '<style>body{font-family:sans-serif;margin:40px;background:#f5f5f5;color:#333} h1{color:#c0392b} pre{background:#fff;padding:20px;border-radius:5px;overflow-x:auto;font-size:14px;line-height:1.5}</style>';
        echo '</head><body>';
        echo '<h1>Application Error</h1>';
        echo '<p><strong>' . htmlspecialchars(get_class($exception)) . '</strong>: ' . htmlspecialchars($exception->getMessage()) . '</p>';
        echo '<p>File: ' . htmlspecialchars($exception->getFile()) . ':' . (int)$exception->getLine() . '</p>';
        echo '<h3>Stack Trace:</h3>';
        echo '<pre>' . htmlspecialchars($exception->getTraceAsString()) . '</pre>';
        echo '</body></html>';
    } else {
        http_response_code(500);
        echo '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><title>Server Error</title></head><body><h1>500 Internal Server Error</h1><p>An unexpected error occurred. Please try again later.</p></body></html>';
    }
    exit;
});

// =============================================================================
// 3. LOAD CORE CLASSES
// =============================================================================

require_once __DIR__ . '/database.php';
require_once __DIR__ . '/core.php';

// =============================================================================
// 4. LOAD OPTIONAL MODULES
// =============================================================================

$optionalFiles = [
    'auth.php',
    'views.php',
    'admin.php',
    'teacher.php',
    'user.php',
    'payment.php',
    'upload.php',
    'api.php',
    'exam.php',
    'publisher.php',
    'botpay.php',
    'study.php',
    'includes/SmsIrGateway.php',
    'includes/MobileVerification.php',
];

foreach ($optionalFiles as $file) {
    $path = __DIR__ . '/' . $file;
    if (file_exists($path)) {
        require_once $path;
    } else {
        error_log("Warning: Optional file not found: {$path}");
    }
}

// =============================================================================
// 5. SECURITY HEADERS
// =============================================================================

if (!headers_sent()) {
    header('X-Frame-Options: DENY');
    header('X-Content-Type-Options: nosniff');
    header('Referrer-Policy: strict-origin-when-cross-origin');
    // 🔥 FIX: بدون این خط، صفحاتی که از HomeController::renderView() رد
    // می‌شوند (مثل صفحه‌ی بازیابی رمز با موبایل) هدر Content-Type را
    // تنظیم نمی‌کردند و بسته به تنظیمات پیش‌فرض سرور/PHP ممکن بود متن
    // فارسیِ UTF-8 به‌صورت کاراکترهای درهم (Ø§Ù...) نمایش داده شود.
    header('Content-Type: text/html; charset=UTF-8');
}

// =============================================================================
// 6. SESSION
// =============================================================================

// درخواست‌های ربات هر چند ثانیه می‌آیند و نباید نشست بسازند
if (class_exists('BotSyncApi') && BotSyncApi::matches()) {
    BotSyncApi::handle();
    exit;
}

Session::start();

// =============================================================================
// 7. ROUTING SETUP
// =============================================================================

$request = new Request();
$response = new Response();

$uri = $request->getUri();

// API routes (if available)
if (strpos($uri, '/api') === 0) {
    if (class_exists('ApiRouter')) {
        $apiRouter = new ApiRouter($request, $response);
        $apiRouter->dispatch();
    } else {
        $response->json(['error' => 'API not available'], 503);
    }
    exit;
}

// =============================================================================
// 8. HOME CONTROLLER
// =============================================================================

class HomeController extends Controller
{
    private function renderView(string $view, array $data = []): void
    {
        if (!headers_sent()) {
            header('Content-Type: text/html; charset=UTF-8');
        }
        if (function_exists('view')) {
            echo view($view, $data);
        } else {
            $this->render('public/' . $view, $data);
        }
    }

    public function home(): void
    {
        try {
            $db = Database::getInstance();
            
            $featuredWebinars = $db->fetchAll(
                "SELECT w.*, u.name as teacher_name 
                 FROM webinars w 
                 JOIN users u ON w.teacher_id = u.id 
                 WHERE w.status = 'published' 
                 ORDER BY w.created_at DESC 
                 LIMIT 6"
            );
            
            $featuredProducts = $db->fetchAll(
                "SELECT p.*, u.name as teacher_name 
                 FROM products p 
                 JOIN users u ON p.teacher_id = u.id 
                 WHERE p.status = 'published' 
                 ORDER BY p.created_at DESC 
                 LIMIT 6"
            );
            
            $totalStudents = (int) $db->fetchColumn("SELECT COUNT(*) FROM users WHERE role = 'student' AND status = 'active'");
            $totalWebinars = (int) $db->fetchColumn("SELECT COUNT(*) FROM webinars WHERE status = 'published'");
            $totalTeachers = (int) $db->fetchColumn("SELECT COUNT(*) FROM users WHERE role = 'teacher' AND status = 'active'");
            
            $satisfactionRate = 0;
            try {
                $tableCheck = $db->fetchColumn(
                    "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES 
                     WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'reviews'"
                );
                if ($tableCheck > 0) {
                    $totalReviews = (int) $db->fetchColumn("SELECT COUNT(*) FROM reviews WHERE status = 'active'");
                    $positiveReviews = (int) $db->fetchColumn("SELECT COUNT(*) FROM reviews WHERE status = 'active' AND rating >= 4");
                    $satisfactionRate = ($totalReviews > 0) ? round(($positiveReviews / $totalReviews) * 100) : 0;
                }
            } catch (Exception $e) {
                error_log('Reviews table not found, skipping satisfaction rate calculation.');
            }
            
            $this->renderView('home', [
                'featuredWebinars' => $featuredWebinars,
                'featuredProducts' => $featuredProducts,
                'pageTitle' => 'Welcome to Study With Mr Creator',
                'totalStudents' => $totalStudents,
                'totalWebinars' => $totalWebinars,
                'totalTeachers' => $totalTeachers,
                'satisfactionRate' => $satisfactionRate,
            ]);
            
        } catch (Exception $e) {
            error_log('HomeController::home error: ' . $e->getMessage());
            $this->renderView('home', [
                'featuredWebinars' => [],
                'featuredProducts' => [],
                'pageTitle' => 'Welcome',
                'error' => 'Unable to load content. Please try again later.',
                'totalStudents' => 0,
                'totalWebinars' => 0,
                'totalTeachers' => 0,
                'satisfactionRate' => 0,
            ]);
        }
    }

    public function bots(): void
    {
        $this->renderView('bots');
    }

    public function products(): void
    {
        try {
            $db = Database::getInstance();
            
            $page = (int) $this->request->get('page', 1);
            $perPage = 12;
            $offset = ($page - 1) * $perPage;
            
            $search = $this->request->get('search', '');
            $category = $this->request->get('category', '');
            
            $sql = "SELECT p.*, u.name as teacher_name 
                    FROM products p 
                    JOIN users u ON p.teacher_id = u.id 
                    WHERE p.status = 'published'";
            $countSql = "SELECT COUNT(*) FROM products p WHERE p.status = 'published'";
            $params = [];
            
            if (!empty($search)) {
                $sql .= " AND (p.name LIKE ? OR p.description LIKE ?)";
                $countSql .= " AND (p.name LIKE ? OR p.description LIKE ?)";
                $searchParam = '%' . $search . '%';
                $params[] = $searchParam;
                $params[] = $searchParam;
            }
            
            if (!empty($category)) {
                $sql .= " AND p.category = ?";
                $countSql .= " AND p.category = ?";
                $params[] = $category;
            }
            
            $sql .= " ORDER BY p.created_at DESC LIMIT " . (int)$perPage . " OFFSET " . (int)$offset;
            
            $products = $db->fetchAll($sql, $params);
            $total = (int) $db->fetchColumn($countSql, $params);
            $totalPages = ceil($total / $perPage);
            
            $categories = $db->fetchAll("SELECT DISTINCT category FROM products WHERE status = 'published' AND category IS NOT NULL AND category != ''");
            
            $this->renderView('products', [
                'pageTitle' => 'محصولات',
                'products' => $products,
                'total' => $total,
                'page' => $page,
                'perPage' => $perPage,
                'totalPages' => $totalPages,
                'search' => $search,
                'category' => $category,
                'categories' => $categories,
            ]);
            
        } catch (Exception $e) {
            error_log('HomeController::products error: ' . $e->getMessage());
            $this->renderView('products', [
                'pageTitle' => 'محصولات',
                'products' => [],
                'total' => 0,
                'page' => 1,
                'perPage' => 12,
                'totalPages' => 0,
                'search' => '',
                'category' => '',
                'categories' => [],
                'error' => 'Unable to load products. Please try again later.',
            ]);
        }
    }

    public function webinars(): void
    {
        try {
            $db = Database::getInstance();
            
            $page = (int) $this->request->get('page', 1);
            $perPage = 12;
            $offset = ($page - 1) * $perPage;
            
            $search = $this->request->get('search', '');
            $status = $this->request->get('status', 'published');
            
            $sql = "SELECT w.*, u.name as teacher_name 
                    FROM webinars w 
                    JOIN users u ON w.teacher_id = u.id 
                    WHERE w.status = ?";
            $countSql = "SELECT COUNT(*) FROM webinars w WHERE w.status = ?";
            $params = [$status];
            
            if (!empty($search)) {
                $sql .= " AND (w.title LIKE ? OR w.description LIKE ?)";
                $countSql .= " AND (w.title LIKE ? OR w.description LIKE ?)";
                $searchParam = '%' . $search . '%';
                $params[] = $searchParam;
                $params[] = $searchParam;
            }
            
            $sql .= " ORDER BY w.scheduled_at DESC LIMIT " . (int)$perPage . " OFFSET " . (int)$offset;
            
            $webinars = $db->fetchAll($sql, $params);
            $total = (int) $db->fetchColumn($countSql, $params);
            $totalPages = ceil($total / $perPage);
            
            $this->renderView('webinars', [
                'pageTitle' => 'وبینارها',
                'webinars' => $webinars,
                'total' => $total,
                'page' => $page,
                'perPage' => $perPage,
                'totalPages' => $totalPages,
                'search' => $search,
                'status' => $status,
            ]);
            
        } catch (Exception $e) {
            error_log('HomeController::webinars error: ' . $e->getMessage());
            $this->renderView('webinars', [
                'pageTitle' => 'وبینارها',
                'webinars' => [],
                'total' => 0,
                'page' => 1,
                'perPage' => 12,
                'totalPages' => 0,
                'search' => '',
                'status' => 'published',
                'error' => 'Unable to load webinars. Please try again later.',
            ]);
        }
    }

    // ================================================================
    // LOGIN METHOD (فقط ایمیل و رمز عبور)
    // ================================================================
    public function login(): void
    {
        // Clear old flash messages
        if (isset($_SESSION['flash_warning'])) unset($_SESSION['flash_warning']);
        if (isset($_SESSION['flash_success'])) unset($_SESSION['flash_success']);
        if (isset($_SESSION['flash_error'])) unset($_SESSION['flash_error']);
        if (isset($_SESSION['flash_info'])) unset($_SESSION['flash_info']);
        
        if (isset($_SESSION['user_id']) && !empty($_SESSION['user_id'])) {
            $role = $_SESSION['role'] ?? 'student';
            if ($role === 'admin') {
                header('Location: ' . BASE_URL . '/admin/dashboard');
            } elseif ($role === 'teacher') {
                header('Location: ' . BASE_URL . '/teacher/dashboard');
            } else {
                header('Location: ' . BASE_URL . '/user/dashboard');
            }
            exit;
        }
        
        if ($this->request->isPost()) {
            $data = $this->request->allPost();
            $validator = new Validator();
            $rules = [
                'email' => 'required|email',
                'password' => 'required|min:6',
            ];
            
            if ($validator->validate($data, $rules)) {
                try {
                    $db = Database::getInstance();
                    $user = $db->fetchOne(
                        "SELECT id, email, password_hash, name, role, status, is_verified FROM users WHERE email = ?",
                        [$data['email']]
                    );
                    
                    if (!$user) {
                        $this->viewData['error'] = 'کاربری با این ایمیل یافت نشد.';
                    } elseif ($user['status'] !== 'active') {
                        $this->viewData['error'] = 'حساب کاربری شما غیرفعال است.';
                    } elseif (!empty($user['password_hash']) && password_verify($data['password'], $user['password_hash'])) {
                        $_SESSION['user_id'] = (int)$user['id'];
                        $_SESSION['role'] = $user['role'] ?? 'student';
                        
                        unset($_SESSION['flash_warning']);
                        unset($_SESSION['flash_success']);
                        unset($_SESSION['flash_error']);
                        unset($_SESSION['flash_info']);
                        
                        session_regenerate_id(true);
                        error_log("✅ Login successful: " . $user['email'] . " | role: " . $user['role']);
                        
                        $role = $user['role'] ?? 'student';
                        if ($role === 'admin') {
                            header('Location: ' . BASE_URL . '/admin/dashboard');
                        } elseif ($role === 'teacher') {
                            header('Location: ' . BASE_URL . '/teacher/dashboard');
                        } else {
                            header('Location: ' . BASE_URL . '/user/dashboard');
                        }
                        exit;
                    } else {
                        $this->viewData['error'] = 'رمز عبور اشتباه است.';
                    }
                } catch (Exception $e) {
                    error_log('Login error: ' . $e->getMessage());
                    $this->viewData['error'] = 'خطایی رخ داده است. لطفاً دوباره تلاش کنید.';
                }
            } else {
                $this->viewData['errors'] = $validator->getErrors();
                $this->viewData['formData'] = $data;
            }
        }
        
        $this->renderView('login', $this->viewData);
    }

    // ================================================================
    // REGISTER METHOD (بدون تایید موبایل در زمان ثبت‌نام)
    // ================================================================
    public function register(): void
    {
        // Clear flash messages
        if (isset($_SESSION['flash_warning'])) unset($_SESSION['flash_warning']);
        if (isset($_SESSION['flash_success'])) unset($_SESSION['flash_success']);
        if (isset($_SESSION['flash_error'])) unset($_SESSION['flash_error']);
        if (isset($_SESSION['flash_info'])) unset($_SESSION['flash_info']);
        
        if (isset($_SESSION['user_id']) && !empty($_SESSION['user_id'])) {
            header('Location: ' . BASE_URL . '/dashboard');
            exit;
        }
        
        if ($this->request->isPost()) {
            $data = $this->request->allPost();
            
            $validator = new Validator();
            $rules = [
                'email'    => 'required|email|max:255|unique:users,email',
                'mobile'   => 'required|mobile|unique:users,mobile',
                'password' => 'required|min:8|confirmed',
                'name'     => 'required|max:100',
            ];
            
            if ($validator->validate($data, $rules)) {
                try {
                    $db = Database::getInstance();
                    $algo = defined('PASSWORD_ALGO') ? PASSWORD_ALGO : PASSWORD_BCRYPT;
                    $options = defined('PASSWORD_OPTIONS') ? PASSWORD_OPTIONS : ['cost' => 12];
                    
                    $code = strtr(trim((string) ($data['code'] ?? '')), array_combine(
                        ['۰','۱','۲','۳','۴','۵','۶','۷','۸','۹'], ['0','1','2','3','4','5','6','7','8','9']));
                    if (!(new MobileVerification())->verifyCode($data['mobile'], $code)) {
                        $this->viewData['error'] = 'کد تایید اشتباه یا منقضی شده است.';
                        $this->viewData['formData'] = $data;
                        $this->renderView('register', $this->viewData);
                        return;
                    }

                    $userId = (int) $db->insert('users', [
                        'email'         => $data['email'],
                        'mobile'        => $data['mobile'],
                        'password_hash' => password_hash($data['password'], $algo, $options),
                        'name'          => $data['name'],
                        'role'          => 'student',
                        'status'        => 'active',
                        'is_verified'   => 1,
                        'created_at'    => date('Y-m-d H:i:s'),
                        'updated_at'    => date('Y-m-d H:i:s'),
                    ]);
                    
                    if ($userId) {
                        $_SESSION['user_id'] = $userId;
                        $_SESSION['role'] = 'student';
                        
                        unset($_SESSION['flash_warning']);
                        unset($_SESSION['flash_success']);
                        unset($_SESSION['flash_error']);
                        unset($_SESSION['flash_info']);
                        
                        session_regenerate_id(true);
                        
                        if (function_exists('set_flash')) {
                            set_flash('success', 'ثبت‌نام با موفقیت انجام شد! ');
                        }
                        
                        header('Location: ' . BASE_URL . '/user/dashboard');
                        exit;
                    }
                } catch (Exception $e) {
                    error_log('Register error: ' . $e->getMessage());
                    $this->viewData['error'] = 'ثبت‌نام ناموفق بود. لطفاً دوباره تلاش کنید.';
                }
            } else {
                $this->viewData['errors'] = $validator->getErrors();
                $this->viewData['formData'] = $data;
            }
        }
        
        $this->renderView('register', $this->viewData);
    }

    public function sendRegisterCode(): void
    {
        $this->requireCsrf();
        $mobile = trim((string) $this->request->post('mobile'));
        if (!preg_match('/^09\d{9}$/', $mobile)) {
            $this->json(['error' => 'شماره را به شکل 09xxxxxxxxx وارد کنید.'], 400);
            return;
        }
        try {
            if (Database::getInstance()->fetchColumn('SELECT COUNT(*) FROM users WHERE mobile = ?', [$mobile]) > 0) {
                $this->json(['error' => 'این شماره قبلاً ثبت‌نام کرده است.'], 400);
                return;
            }
            $verification = new MobileVerification();
            $canSend = $verification->canSend($mobile);
            if (!$canSend['allowed']) {
                $this->json(['error' => $canSend['message']], 429);
                return;
            }
            $code = $verification->generateCode();
            $verification->storeCode($mobile, $code);
            (new SmsIrGateway())->sendVerificationCode($mobile, $code);
            $this->json(['success' => true, 'message' => 'کد ارسال شد. تا ۵ دقیقه معتبر است.']);
        } catch (Exception $e) {
            error_log('Register SMS error: ' . $e->getMessage());
            $this->json(['error' => 'ارسال پیامک ناموفق بود. کمی بعد دوباره امتحان کنید.'], 500);
        }
    }

    // ================================================================
    // SEND VERIFICATION CODE (برای تایید موبایل در پروفایل)
    // ================================================================
    public function sendVerification(): void
    {
        if (!$this->request->isPost()) {
            $this->json(['error' => 'Method not allowed'], 405);
            return;
        }
        $this->requireCsrf();

        $mobile = $this->request->post('mobile');
        $userId = Session::getUserId();

        if (!$mobile) {
            $this->json(['error' => 'شماره موبایل الزامی است.'], 400);
            return;
        }

        // اعتبارسنجی شماره
        $validator = new Validator();
        if (!$validator->validate(['mobile' => $mobile], ['mobile' => 'required|mobile'])) {
            $this->json(['error' => 'شماره موبایل معتبر نیست.'], 400);
            return;
        }

        // بررسی اینکه شماره متعلق به کاربر جاری باشد
        $db = Database::getInstance();
        $user = $db->fetchOne("SELECT mobile, is_verified FROM users WHERE id = ?", [$userId]);
        if (!$user) {
            $this->json(['error' => 'کاربر یافت نشد.'], 404);
            return;
        }
        if ($user['is_verified'] == 1 && $user['mobile'] === $mobile) {
            $this->json(['error' => 'این شماره موبایل قبلاً تایید شده است.'], 400);
            return;
        }

        // بررسی محدودیت ارسال
        $verification = new MobileVerification();
        $canSend = $verification->canSend($mobile);
        if (!$canSend['allowed']) {
            $this->json([
                'error' => $canSend['message'],
                'blocked_until' => $canSend['blocked_until']
            ], 429);
            return;
        }

        // تولید و ذخیره کد
        $code = $verification->generateCode();
        $verification->storeCode($mobile, $code);

        // ارسال کد از طریق SMS
        try {
            $sms = new SmsIrGateway();
            $sent = $sms->sendVerificationCode($mobile, $code);
            if (!$sent) {
                throw new Exception('ارسال پیامک با خطا مواجه شد.');
            }
            $this->json([
                'success' => true, 
                'message' => 'کد تایید به شماره شما ارسال شد. لطفاً ۱ الی ۲ دقیقه صبر کنید تا پیامک برسد و سپس کد را وارد کنید.'
            ]);
        } catch (Exception $e) {
            error_log('SMS send error: ' . $e->getMessage());
            $this->json(['error' => 'خطا در ارسال پیامک. لطفاً دوباره تلاش کنید.'], 500);
        }
    }

    // ================================================================
    // VERIFY MOBILE CODE (تایید موبایل در پروفایل)
    // ================================================================
    public function verifyMobile(): void
    {
        if (!$this->request->isPost()) {
            $this->json(['error' => 'Method not allowed'], 405);
            return;
        }
        $this->requireCsrf();

        $mobile = $this->request->post('mobile');
        $code = $this->request->post('code');
        $userId = Session::getUserId();

        if (!$mobile || !$code) {
            $this->json(['error' => 'شماره و کد تایید الزامی است.'], 400);
            return;
        }

        // بررسی اینکه شماره متعلق به کاربر جاری باشد
        $db = Database::getInstance();
        $user = $db->fetchOne("SELECT id, mobile FROM users WHERE id = ?", [$userId]);
        if (!$user) {
            $this->json(['error' => 'کاربر یافت نشد.'], 404);
            return;
        }
        if ($user['mobile'] !== $mobile) {
            $this->json(['error' => 'شماره موبایل با شماره ثبت‌شده مطابقت ندارد.'], 400);
            return;
        }

        $verification = new MobileVerification();
        $verified = $verification->verifyCode($mobile, $code);

        if (!$verified) {
            $this->json(['error' => 'کد تایید نامعتبر یا منقضی شده است.'], 400);
            return;
        }

        // تایید شماره موبایل
        $db->update('users', ['is_verified' => 1, 'updated_at' => date('Y-m-d H:i:s')], ['id' => $userId]);

        $this->json([
            'success' => true,
            'message' => 'شماره موبایل با موفقیت تایید شد.'
        ]);
    }

    // ================================================================
    // RESET PASSWORD WITH MOBILE (فقط برای کاربران تایید شده)
    // ================================================================
    public function resetPasswordMobileForm(): void
    {
        $this->renderView('public/reset_password_mobile');
    }

    public function resetPasswordMobile(): void
    {
        if (!$this->request->isPost()) {
            $this->json(['error' => 'Method not allowed'], 405);
            return;
        }
        $this->requireCsrf();

        $mobile = $this->request->post('mobile');

        if (!$mobile) {
            $this->json(['error' => 'شماره موبایل الزامی است.'], 400);
            return;
        }

        // بررسی اینکه شماره در سیستم وجود دارد و تایید شده است
        $db = Database::getInstance();
        $user = $db->fetchOne("SELECT id, is_verified FROM users WHERE mobile = ?", [$mobile]);
        if (!$user) {
            $this->json(['error' => 'کاربری با این شماره موبایل یافت نشد.'], 404);
            return;
        }
        if ($user['is_verified'] != 1) {
            $this->json(['error' => 'این شماره موبایل تایید نشده است. لطفاً ابتدا شماره خود را در پروفایل تایید کنید.'], 403);
            return;
        }

        // تولید و ارسال کد تایید برای بازیابی
        $verification = new MobileVerification();
        $canSend = $verification->canSend($mobile);
        if (!$canSend['allowed']) {
            $this->json([
                'error' => $canSend['message'],
                'blocked_until' => $canSend['blocked_until']
            ], 429);
            return;
        }

        $code = $verification->generateCode();
        $verification->storeCode($mobile, $code);

        try {
            $sms = new SmsIrGateway();
            $sent = $sms->sendVerificationCode($mobile, $code);
            if (!$sent) {
                throw new Exception('ارسال پیامک با خطا مواجه شد.');
            }
            // ذخیره شماره در سشن برای مرحله بعد
            Session::set('reset_mobile', $mobile);
            $this->json([
                'success' => true,
                'message' => 'کد تایید به شماره شما ارسال شد. لطفاً ۱ الی ۲ دقیقه صبر کنید.'
            ]);
        } catch (Exception $e) {
            error_log('SMS send error: ' . $e->getMessage());
            $this->json(['error' => 'خطا در ارسال پیامک. لطفاً دوباره تلاش کنید.'], 500);
        }
    }

    public function resetPasswordConfirm(): void
    {
        if (!$this->request->isPost()) {
            $this->json(['error' => 'Method not allowed'], 405);
            return;
        }
        $this->requireCsrf();

        $mobile = Session::get('reset_mobile');
        if (!$mobile) {
            $this->json(['error' => 'شماره موبایل تأیید نشده است.'], 403);
            return;
        }

        $code = $this->request->post('code');
        $password = $this->request->post('password');
        $confirm = $this->request->post('password_confirmation');

        if (!$code) {
            $this->json(['error' => 'کد تایید الزامی است.'], 400);
            return;
        }

        if (!$password || $password !== $confirm) {
            $this->json(['error' => 'رمز عبور و تکرار آن مطابقت ندارند.'], 400);
            return;
        }

        $validator = new Validator();
        if (!$validator->validate(['password' => $password], ['password' => 'required|min:8'])) {
            $this->json(['error' => 'رمز عبور باید حداقل ۸ کاراکتر باشد.'], 400);
            return;
        }

        // تأیید کد
        $verification = new MobileVerification();
        $verified = $verification->verifyCode($mobile, $code);

        if (!$verified) {
            $this->json(['error' => 'کد تایید نامعتبر یا منقضی شده است.'], 400);
            return;
        }

        // به‌روزرسانی رمز عبور
        $db = Database::getInstance();
        $user = $db->fetchOne("SELECT id FROM users WHERE mobile = ?", [$mobile]);
        if (!$user) {
            $this->json(['error' => 'کاربر یافت نشد.'], 404);
            return;
        }

        $algo = defined('PASSWORD_ALGO') ? PASSWORD_ALGO : PASSWORD_BCRYPT;
        $options = defined('PASSWORD_OPTIONS') ? PASSWORD_OPTIONS : ['cost' => 12];
        $hashed = password_hash($password, $algo, $options);

        $db->update('users', ['password_hash' => $hashed, 'updated_at' => date('Y-m-d H:i:s')], ['id' => $user['id']]);

        Session::remove('reset_mobile');

        $this->json(['success' => true, 'message' => 'رمز عبور با موفقیت تغییر کرد.', 'redirect' => '/login']);
    }

    public function logout(): void
    {
        $_SESSION = [];
        session_destroy();
        session_regenerate_id(true);
        header('Location: ' . BASE_URL . '/login');
        exit;
    }

    // ================================================================
    // OLD RESET PASSWORD (ریدایرکت به موبایل)
    // ================================================================
    public function resetPassword(): void
    {
        $this->redirect('/reset-password-mobile');
        return;
    }

    public function passwordReset(): void
    {
        $this->redirect('/reset-password-mobile');
        return;
    }

    public function productDetail(): void
    {
        $productId = (int) $this->request->routeParam('id');
        try {
            $db = Database::getInstance();
            $product = $db->fetchOne(
                "SELECT p.*, u.name as teacher_name, u.email as teacher_email
                 FROM products p
                 JOIN users u ON p.teacher_id = u.id
                 WHERE p.id = ? AND p.status = 'published'",
                [$productId]
            );
            if (!$product) {
                $this->response->setStatusCode(404);
                $this->renderView('errors/404', ['pageTitle' => 'Product Not Found']);
                return;
            }
            $this->renderView('product_detail', [
                'pageTitle' => $product['name'],
                'product' => $product,
            ]);
        } catch (Exception $e) {
            error_log('Product detail error: ' . $e->getMessage());
            $this->response->setStatusCode(500);
            $this->renderView('errors/500', ['pageTitle' => 'Error']);
        }
    }

    public function webinarDetail(): void
    {
        $webinarId = (int) $this->request->routeParam('id');
        try {
            $db = Database::getInstance();
            $webinar = $db->fetchOne(
                "SELECT w.*, u.name as teacher_name, u.email as teacher_email
                 FROM webinars w
                 JOIN users u ON w.teacher_id = u.id
                 WHERE w.id = ? AND w.status = 'published'",
                [$webinarId]
            );
            if (!$webinar) {
                $this->response->setStatusCode(404);
                $this->renderView('errors/404', ['pageTitle' => 'Webinar Not Found']);
                return;
            }
            $this->renderView('webinar_detail', [
                'pageTitle' => $webinar['title'],
                'webinar' => $webinar,
            ]);
        } catch (Exception $e) {
            error_log('Webinar detail error: ' . $e->getMessage());
            $this->response->setStatusCode(500);
            $this->renderView('errors/500', ['pageTitle' => 'Error']);
        }
    }

    public function dashboardRedirect(): void
    {
        if (!isset($_SESSION['user_id']) || empty($_SESSION['user_id'])) {
            header('Location: ' . BASE_URL . '/login');
            exit;
        }
        $role = $_SESSION['role'] ?? 'student';
        if ($role === 'admin') {
            header('Location: ' . BASE_URL . '/admin/dashboard');
        } elseif ($role === 'teacher') {
            header('Location: ' . BASE_URL . '/teacher/dashboard');
        } else {
            header('Location: ' . BASE_URL . '/user/dashboard');
        }
        exit;
    }
}

// =============================================================================
// 9. ROUTER DEFINITIONS
// =============================================================================

$router = new Router($request, $response);

// =============================================================================
// PUBLIC ROUTES
// =============================================================================
$router->get('/', 'HomeController', 'home');
$router->get('/home', 'HomeController', 'home');
$router->get('/login', 'HomeController', 'login');
$router->post('/login', 'HomeController', 'login');
$router->get('/register', 'HomeController', 'register');
$router->post('/register', 'HomeController', 'register');
$router->post('/register/send-code', 'HomeController', 'sendRegisterCode');
$router->get('/logout', 'HomeController', 'logout');
$router->get('/reset-password', 'HomeController', 'resetPassword');   // ریدایرکت به موبایل
$router->post('/reset-password', 'HomeController', 'resetPassword');
$router->get('/password-reset', 'HomeController', 'passwordReset');
$router->post('/password-reset', 'HomeController', 'passwordReset');
$router->get('/product/{id}', 'HomeController', 'productDetail');
$router->get('/webinar/{id}', 'HomeController', 'webinarDetail');
$router->get('/dashboard', 'HomeController', 'dashboardRedirect');

// =============================================================================
// PUBLIC LISTING PAGES
// =============================================================================
$router->get('/products', 'HomeController', 'products');
$router->get('/bots', 'HomeController', 'bots');
$router->get('/webinars', 'HomeController', 'webinars');

// =============================================================================
// MOBILE VERIFICATION ROUTES (برای تایید در پروفایل و بازیابی)
// =============================================================================
$router->post('/send-verification', 'HomeController', 'sendVerification');
$router->post('/verify-mobile', 'HomeController', 'verifyMobile');
$router->post('/reset-password-mobile', 'HomeController', 'resetPasswordMobile');
$router->get('/reset-password-mobile', 'HomeController', 'resetPasswordMobileForm');
$router->post('/reset-password-confirm', 'HomeController', 'resetPasswordConfirm');

// =============================================================================
// PAYMENT ROUTES
// =============================================================================
$router->get('/payment/saman-gateway', 'PaymentController', 'samanGateway');
$router->get('/payment/success', 'PaymentController', 'success');
$router->post('/payment/success', 'PaymentController', 'success');
$router->get('/payment/cancel', 'PaymentController', 'cancel');
$router->post('/payment/webhook', 'PaymentController', 'webhook');
$router->post('/payment/checkout', 'PaymentController', 'checkout');
$router->post('/payment/refund/{id}', 'PaymentController', 'refund');

$router->get('/study/timer', 'StudyController', 'timer');
$router->get('/study/goal', 'StudyController', 'goal');
$router->get('/study/report', 'StudyController', 'report');
$router->get('/botpay', 'BotPayController', 'show');
$router->get('/botpay/buy', 'BotPayController', 'buy');
$router->post('/botpay/buy', 'BotPayController', 'buy');
$router->get('/botpay/mine', 'BotPayController', 'mine');
$router->post('/botpay/pay', 'BotPayController', 'pay');
$router->get('/botpay/callback', 'BotPayController', 'callback');
$router->post('/botpay/callback', 'BotPayController', 'callback');

// =============================================================================
// ADMIN ROUTES
// =============================================================================
$router->get('/admin', 'AdminController', 'dashboard');
$router->get('/admin/dashboard', 'AdminController', 'dashboard');
$router->get('/admin/users', 'AdminController', 'users');
$router->get('/admin/users/create', 'AdminController', 'createUser');
$router->post('/admin/users/create', 'AdminController', 'createUser');
$router->get('/admin/users/edit/{id}', 'AdminController', 'editUser');
$router->post('/admin/users/edit/{id}', 'AdminController', 'editUser');
$router->post('/admin/users/delete/{id}', 'AdminController', 'deleteUser');

$router->get('/admin/webinars', 'AdminController', 'webinars');
$router->get('/admin/webinars/create', 'AdminController', 'createWebinar');
$router->post('/admin/webinars/create', 'AdminController', 'createWebinar');
$router->get('/admin/webinars/edit/{id}', 'AdminController', 'editWebinar');
$router->post('/admin/webinars/edit/{id}', 'AdminController', 'editWebinar');
$router->post('/admin/webinars/delete/{id}', 'AdminController', 'deleteWebinar');

$router->get('/admin/products', 'AdminController', 'products');
$router->get('/admin/products/create', 'AdminController', 'createProduct');
$router->post('/admin/products/create', 'AdminController', 'createProduct');
$router->get('/admin/products/edit/{id}', 'AdminController', 'editProduct');
$router->post('/admin/products/edit/{id}', 'AdminController', 'editProduct');
$router->post('/admin/products/delete/{id}', 'AdminController', 'deleteProduct');

$router->get('/admin/orders', 'AdminController', 'orders');
$router->get('/admin/orders/{id}', 'AdminController', 'viewOrder');
$router->post('/admin/orders/{id}/status', 'AdminController', 'updateOrderStatus');

$router->get('/admin/backups', 'AdminController', 'backups');
$router->post('/admin/backups/create', 'AdminController', 'createBackup');
$router->post('/admin/backups/{id}/restore', 'AdminController', 'restoreBackup');
$router->post('/admin/backups/{id}/delete', 'AdminController', 'deleteBackup');

$router->get('/admin/logs', 'AdminController', 'logs');
$router->get('/admin/settings', 'AdminController', 'settings');
$router->post('/admin/settings', 'AdminController', 'settings');

$router->get('/admin/certificates', 'AdminController', 'certificates');
$router->post('/admin/certificates/upload-template', 'AdminController', 'uploadTemplate');
$router->post('/admin/certificates/save-positions', 'AdminController', 'savePositions');
$router->post('/admin/certificates/generate', 'AdminController', 'generateCertificates');
$router->post('/admin/certificates/get-users', 'AdminController', 'getUsersForCertificate');
$router->post('/admin/certificates/send-notification', 'AdminController', 'sendCertificateNotification');
$router->post('/admin/orders/{id}/confirm', 'AdminController', 'confirmOrder');
$router->post('/admin/orders/{id}/cancel', 'AdminController', 'cancelOrder');
$router->post('/admin/orders/{id}/delete', 'AdminController', 'deleteOrder');

// =============================================================================
// EXAM ROUTES
// =============================================================================
$router->get('/admin/exam', 'ExamController', 'index');
$router->post('/admin/exam/generate', 'ExamController', 'generate');
$router->post('/admin/exam/preview', 'ExamController', 'preview');
$router->get('/admin/exam/download-sample', 'ExamController', 'downloadSample');

// =============================================================================
// PUBLISHER ROUTES
// =============================================================================
$router->get('/admin/publisher', 'PublisherController', 'index');
$router->get('/admin/publisher/create', 'PublisherController', 'create');
$router->get('/admin/publisher/edit/{id}', 'PublisherController', 'edit');
$router->post('/admin/publisher/save', 'PublisherController', 'save');
$router->post('/admin/publisher/delete/{id}', 'PublisherController', 'delete');
$router->post('/admin/publisher/preview', 'PublisherController', 'preview');
$router->get('/admin/publisher/export/{id}', 'PublisherController', 'exportPdf');

// =============================================================================
// TEACHER ROUTES
// =============================================================================
$router->get('/teacher', 'TeacherController', 'dashboard');
$router->get('/teacher/dashboard', 'TeacherController', 'dashboard');
$router->get('/teacher/webinars', 'TeacherController', 'webinars');
$router->get('/teacher/webinars/create', 'TeacherController', 'createWebinar');
$router->post('/teacher/webinars/create', 'TeacherController', 'createWebinar');
$router->get('/teacher/webinars/edit/{id}', 'TeacherController', 'editWebinar');
$router->post('/teacher/webinars/edit/{id}', 'TeacherController', 'editWebinar');
$router->post('/teacher/webinars/delete/{id}', 'TeacherController', 'deleteWebinar');
$router->post('/teacher/webinars/cancel/{id}', 'TeacherController', 'cancelWebinar');
$router->get('/teacher/webinars/{id}/attendees', 'TeacherController', 'attendees');

$router->post('/teacher/webinars/{id}/upload-recording', 'TeacherController', 'uploadRecording');
$router->post('/teacher/webinars/{id}/upload-attachment', 'TeacherController', 'uploadWebinarAttachment');

$router->get('/teacher/products', 'TeacherController', 'products');
$router->get('/teacher/products/create', 'TeacherController', 'createProduct');
$router->post('/teacher/products/create', 'TeacherController', 'createProduct');
$router->get('/teacher/products/edit/{id}', 'TeacherController', 'editProduct');
$router->post('/teacher/products/edit/{id}', 'TeacherController', 'editProduct');
$router->post('/teacher/products/delete/{id}', 'TeacherController', 'deleteProduct');
$router->post('/teacher/products/{id}/upload-file', 'TeacherController', 'uploadProductFile');
$router->get('/teacher/sales', 'TeacherController', 'sales');
$router->get('/teacher/tickets', 'TeacherController', 'tickets');
$router->post('/teacher/tickets/{id}/mark-used', 'TeacherController', 'markTicketUsed');
$router->get('/teacher/profile', 'TeacherController', 'profile');
$router->post('/teacher/profile', 'TeacherController', 'profile');
$router->post('/teacher/profile/upload-pic', 'TeacherController', 'uploadProfilePic');

// =============================================================================
// USER ROUTES
// =============================================================================
$router->get('/user', 'UserController', 'dashboard');
$router->get('/user/dashboard', 'UserController', 'dashboard');
$router->get('/user/profile', 'UserController', 'profile');
$router->post('/user/profile', 'UserController', 'profile');
$router->get('/user/change-password', 'UserController', 'changePassword');
$router->post('/user/change-password', 'UserController', 'changePassword');
$router->post('/user/profile/upload-pic', 'UserController', 'uploadProfilePic');
$router->get('/user/orders', 'UserController', 'orders');
$router->get('/user/orders/{id}', 'UserController', 'viewOrder');
$router->get('/user/tickets', 'UserController', 'tickets');
$router->get('/user/tickets/{id}', 'UserController', 'viewTicket');
$router->get('/user/downloads', 'UserController', 'downloads');
$router->get('/user/downloads/{id}', 'UserController', 'downloadProduct');
$router->get('/user/notifications', 'UserController', 'notifications');
$router->post('/user/notifications/read', 'UserController', 'markNotificationRead');
$router->post('/user/notifications/read-all', 'UserController', 'markAllNotificationsRead');
$router->get('/user/notifications/count', 'UserController', 'notificationCount');
$router->get('/user/deactivate', 'UserController', 'deactivate');
$router->post('/user/deactivate', 'UserController', 'deactivate');
$router->get('/user/certificates', 'UserController', 'certificates');
$router->get('/user/support', 'UserController', 'support');
$router->post('/user/support', 'UserController', 'support');
$router->get('/user/payments', 'UserController', 'payments');
$router->get('/admin/reports', 'AdminController', 'reports');
$router->get('/admin/broadcast', 'AdminController', 'broadcast');
$router->post('/admin/broadcast', 'AdminController', 'broadcast');
$router->get('/admin/export', 'AdminController', 'export');
$router->get('/admin/support', 'AdminController', 'support');
$router->post('/admin/support', 'AdminController', 'support');
$router->get('/user/certificates/download/{id}', 'UserController', 'downloadCertificate');
$router->get('/user/watch-webinar/{id}', 'UserController', 'watchWebinar');
$router->get('/user/download/webinar-attachment/{id}', 'UserController', 'downloadWebinarAttachment');

// =============================================================================
// USER SAVE NATIONAL CODE ROUTE
// =============================================================================
$router->post('/user/save-national-code', 'UserController', 'saveNationalCode');

// =============================================================================
// UPLOAD ROUTES
// =============================================================================
$router->post('/upload', 'UploadController', 'upload');
$router->post('/upload/delete', 'UploadController', 'delete');
$router->get('/upload/list', 'UploadController', 'list');

// =============================================================================
// 10. DISPATCH
// =============================================================================

$router->dispatch();

// =============================================================================
// End of index.php
// =============================================================================