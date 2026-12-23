<?php
/** قالب مشترک پنل ادمین و دبیر */
$isAdminPanel = ($panel ?? 'admin') === 'admin';
// برای افزودن گزینه: [آدرس، آیکون، عنوان]
$nav = $isAdminPanel ? [
    ['admin/dashboard', 'gauge', 'داشبورد'], ['admin/users', 'users', 'کاربران'],
    ['admin/webinars', 'video', 'وبینارها'], ['admin/products', 'box', 'محصولات'],
    ['admin/orders', 'receipt', 'سفارش‌ها'], ['admin/certificates', 'certificate', 'گواهینامه‌ها'],
    ['admin/exam', 'file-pen', 'آزمون‌ساز'], ['admin/publisher', 'book', 'ناشر'],
    ['admin/reports', 'chart-column', 'گزارش فروش'], ['admin/broadcast', 'bullhorn', 'اعلان همگانی'],
    ['admin/export', 'file-excel', 'خروجی اکسل'], ['admin/support', 'headset', 'پشتیبانی'], ['admin/backups', 'database', 'پشتیبان‌ها'], ['admin/logs', 'clock-rotate-left', 'لاگ‌ها'],
    ['admin/settings', 'gear', 'تنظیمات'],
] : [
    ['teacher/dashboard', 'gauge', 'داشبورد'], ['teacher/webinars', 'video', 'وبینارها'],
    ['teacher/products', 'box', 'محصولات'], ['teacher/sales', 'chart-line', 'فروش'],
    ['teacher/tickets', 'ticket', 'بلیت‌ها'], ['teacher/profile', 'user', 'پروفایل'],
];
$path = rtrim((string) parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/');
?>
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="csrf-token" content="<?php echo Session::getCsrfToken(); ?>">
    <title><?php echo e($pageTitle ?? ($isAdminPanel ? 'پنل مدیریت' : 'پنل دبیر')); ?> | SWMC</title>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css">
    <link rel="stylesheet" href="<?php echo asset('css/style.css'); ?>">
    <?php echo $extraStyles ?? ''; ?>
    <link rel="stylesheet" href="<?php echo asset('css/panel.css'); ?>">
</head>
<body class="panel">
    <nav class="p-side">
        <a class="p-brand" href="<?php echo url('/'); ?>">SWMC <small><?php echo $isAdminPanel ? 'مدیریت' : 'دبیر'; ?></small></a>
        <?php foreach ($nav as [$route, $icon, $label]): ?>
            <?php $active = str_ends_with($path, '/' . $route) || str_contains($path, '/' . $route . '/'); ?>
            <a class="p-link<?php echo $active ? ' active' : ''; ?>" href="<?php echo url($route); ?>"><i class="fas fa-<?php echo $icon; ?>"></i><?php echo $label; ?></a>
        <?php endforeach; ?>
        <a class="p-link p-out" href="<?php echo url('logout'); ?>"><i class="fas fa-right-from-bracket"></i>خروج</a>
    </nav>
    <main class="p-main">
        <div class="p-wrap">
            <header class="p-head">
                <h1><?php echo $isAdminPanel ? e($pageTitle ?? 'پنل مدیریت') : 'پنل دبیر'; ?></h1>
                <span><?php echo e($user['name'] ?? $user['first_name'] ?? ''); ?></span>
            </header>
            <?php foreach (['success' => 'success', 'error' => 'danger', 'warning' => 'warning'] as $key => $type): ?>
                <?php if ($msg = flash($key)): ?><div class="alert alert-<?php echo $type; ?> flash"><?php echo e($msg); ?></div><?php endif; ?>
            <?php endforeach; ?>
            <?php if ($isAdminPanel && !empty($error)): ?><div class="alert alert-danger"><?php echo e($error); ?></div><?php endif; ?>
            <?php if ($isAdminPanel && !empty($success)): ?><div class="alert alert-success"><?php echo e($success); ?></div><?php endif; ?>
            <?php echo $content; ?>
        </div>
    </main>
    <div class="toast-container" id="toastContainer" style="position:fixed;bottom:20px;left:20px;right:auto;top:auto;z-index:9999;display:flex;flex-direction:column;gap:10px;max-width:calc(100% - 40px)"></div>
    <script src="<?php echo asset('js/app.js'); ?>"></script>
    <?php echo $extraScripts ?? ''; ?>
    <script>
        function showToast(msg, type = 'info', title = '') {
            const box = document.getElementById('toastContainer');
            const el = document.createElement('div');
            el.className = 'toast toast-' + type;
            el.innerHTML = '<div><b>' + (title || '') + '</b><div>' + msg + '</div></div>';
            box.appendChild(el);
            setTimeout(() => el.remove(), 4500);
        }
        document.querySelectorAll('.alert.flash').forEach(el => setTimeout(() => el.remove(), 6000));
    </script>
<?php echo BotPayController::banner(); ?>
</body>
</html>
