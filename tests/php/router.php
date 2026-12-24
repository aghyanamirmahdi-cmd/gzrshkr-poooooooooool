<?php
// فقط برای تست HTTP واقعی با php -S
declare(strict_types=1);
$path = (string) parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH);
if (preg_match('~^/assets/((css|js|fonts)/[\w.\-]+)$~', $path, $m)) {   // فایل‌های ثابتی که Apache خودش می‌دهد
    header('Content-Type: ' . ['css' => 'text/css', 'js' => 'application/javascript', 'fonts' => 'font/ttf'][$m[2]]);
    readfile(rtrim((string) getenv('SITE_DIR'), '/') . "/assets/$m[1]");
    return;
}
require __DIR__ . '/shim.php';
if (ExamWeb::matches()) {
    ExamWeb::handle();
} else {
    http_response_code(404);
}
