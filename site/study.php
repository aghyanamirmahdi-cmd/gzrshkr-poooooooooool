<?php

/**
 * study.php — ابزارهای مطالعه‌ی همگام با ربات
 *
 *   /study/timer   تایمر مطالعه        ← «ثبت در ربات»   (/start st_<دقیقه>)
 *   /study/goal    برنامه‌ریز هدف ماهانه ← «ثبت در ربات»   (/start goal_<ساعت>_<تست>_<صفحه>)
 *   /study/report  کارنامه              ← لینک امضاشده‌ای که ربات از «آمار من» می‌سازد
 *
 * سایت و ربات به هم وصل نمی‌شوند؛ داده فقط از طریق خود کاربر جابه‌جا می‌شود (سازگار با فیلترینگ).
 * آنچه از سایت به ربات می‌رود امضا ندارد (مثل ثبت دستی است) و ربات قبل از ذخیره تأیید می‌گیرد.
 */

declare(strict_types=1);

class StudyController extends Controller
{
    private const COOKIE = 'study_report';

    public function timer(): void
    {
        $this->layout('تایمر مطالعه', 'timer',
            '<p class="clock" id="clock" dir="ltr">00:00:00</p>'
            . '<div class="row"><button class="btn" id="toggle" type="button">شروع</button><button class="btn alt" id="reset" type="button">صفر</button></div>'
            . '<p class="dim">می‌توانی صفحه را ببندی؛ زمان از دست نمی‌رود.</p>'
            . '<label>دقیقه‌ای که ثبت شود<input id="minutes" type="number" min="1" max="960" inputmode="numeric"></label>'
            . $this->sendBlock('ثبت در ربات'));
    }

    public function goal(): void
    {
        $this->layout('برنامه‌ریز هدف ماهانه', 'goal',
            '<label>ساعت مطالعه در روز<input id="h" type="number" min="0" max="18" step="0.5" value="6" inputmode="decimal"></label>'
            . '<label>تعداد تست در روز<input id="t" type="number" min="0" max="1000" value="50" inputmode="numeric"></label>'
            . '<label>صفحه در روز<input id="p" type="number" min="0" max="1000" value="20" inputmode="numeric"></label>'
            . '<label>روز مطالعه در هفته<input id="w" type="number" min="1" max="7" value="6" inputmode="numeric"></label>'
            . '<p class="price" id="summary"></p>'
            . $this->sendBlock('تنظیم هدف در ربات'));
    }

    public function report(): void
    {
        if ($this->request->get('forget', '') !== '') {
            $this->cookie('', 1);
            unset($_COOKIE[self::COOKIE]);
        }
        $data = (string) $this->request->get('d', '');
        $sig = (string) $this->request->get('s', '');
        $fromLink = $data !== '';
        if (!$fromLink && is_string($_COOKIE[self::COOKIE] ?? null)) {
            [$data, $sig] = array_pad(explode('~', $_COOKIE[self::COOKIE], 2), 2, '');
        }
        $r = $this->parse($data, $sig);
        if ($r === null) {
            $this->layout('کارنامهٔ من', '', '<p>' . ($fromLink ? 'این لینک معتبر نیست. از ربات دوباره بگیر.' : 'هنوز کارنامه‌ای نیامده.')
                . '</p><p class="dim">در ربات «📊 آمار من» را بزن و بعد «🌐 کارنامه در سایت».</p>' . $this->botLink());
            return;
        }
        if ($fromLink) {
            $this->cookie($data . '~' . $sig, time() + 30 * 86400);
        }
        $hours = static fn (int $min): string => rtrim(rtrim(number_format($min / 60, 1), '0'), '.');
        $max = max(1, max($r['days']));
        $bars = '';
        foreach ($r['days'] as $i => $min) {
            $ago = count($r['days']) - 1 - $i;
            $bars .= '<i style="height:' . (int) round($min / $max * 100) . '%" title="' . e(($ago ? $ago . ' روز قبل' : 'امروزِ کارنامه') . ': ' . $hours($min) . ' ساعت') . '"></i>';
        }
        $goals = '';
        foreach ([['ساعت', $r['mh'] / 60, $r['gh']], ['تست', $r['mt'], $r['gt']], ['صفحه', $r['mp'], $r['gp']]] as [$name, $done, $goal]) {
            if ($goal > 0) {
                $pct = (int) min(100, round($done / $goal * 100));
                $goals .= '<p>' . $name . ': ' . number_format(floor($done)) . ' از ' . number_format($goal) . ' (' . $pct . '٪)</p>'
                    . '<div class="track"><b style="width:' . $pct . '%"></b></div>';
            }
        }
        $stat = static fn (string $v, string $label): string => '<div><strong>' . e($v) . '</strong><span>' . $label . '</span></div>';
        $this->layout('کارنامهٔ من', '',
            '<p class="dim">وضعیت در ' . e(self::when($r['ts'])) . ' · برای تازه‌شدن، دوباره از ربات باز کن.</p>'
            . '<div class="stats">'
            . $stat($hours((int) end($r['days'])), 'ساعت امروز')
            . $stat($hours(array_sum(array_slice($r['days'], -7))), 'ساعت ۷ روز')
            . $stat($hours($r['mh']), 'ساعت این ماه')
            . $stat((string) $r['streak'], 'استریک')
            . $stat((string) $r['best'], 'بهترین استریک')
            . $stat(number_format($r['mt']), 'تست ماه')
            . '</div><h2>۱۴ روز اخیر</h2><div class="bars" dir="ltr">' . $bars . '</div>'
            . ($goals !== '' ? '<h2>هدف ماه</h2>' . $goals : '<p><a href="' . e(url('/study/goal')) . '">هدف ماهانه تعیین کن</a></p>')
            . $this->botLink()
            . '<p class="dim"><a href="' . e(url('/study/report') . '?forget=1') . '">پاک‌کردن از این مرورگر</a></p>');
    }

    /** ts.streak.best.دقیقه‌ماه.تست‌ماه.صفحه‌ماه.هدف‌ساعت.هدف‌تست.هدف‌صفحه.دقیقه‌ی۱۴روز(با -) */
    private function parse(string $data, string $sig): ?array
    {
        if ($data === '' || strlen($data) > 300) {
            return null;
        }
        $valid = false;
        foreach ([BOT_PAY_SECRET, BOT_PAY_SECRET_OLD] as $key) {
            $valid = $valid || (strlen($key) >= 32 && hash_equals(hash_hmac('sha256', 'stats|' . $data, $key), $sig));
        }
        if (!$valid || !preg_match('/^\d{9,11}(\.\d{1,7}){8}\.\d{1,4}(-\d{1,4}){13}$/', $data)) {
            return null;
        }
        $p = explode('.', $data);
        $r = array_combine(['ts', 'streak', 'best', 'mh', 'mt', 'mp', 'gh', 'gt', 'gp'], array_map('intval', array_slice($p, 0, 9)));
        $r['days'] = array_map('intval', explode('-', $p[9]));
        return $r;
    }

    /** تاریخ شمسی؛ اگر افزونه‌ی intl روی هاست نباشد، میلادی */
    private static function when(int $ts): string
    {
        if (class_exists('IntlDateFormatter')) {
            $f = new IntlDateFormatter('fa_IR@calendar=persian', IntlDateFormatter::FULL, IntlDateFormatter::FULL,
                'Asia/Tehran', IntlDateFormatter::TRADITIONAL, 'd MMMM، ساعت HH:mm');
            $text = $f->format($ts);
            if (is_string($text)) {
                return $text;
            }
        }
        return date('Y-m-d H:i', $ts);
    }

    private function cookie(string $value, int $expires): void
    {
        if (!headers_sent()) {
            setcookie(self::COOKIE, $value, ['expires' => $expires, 'path' => '/study', 'secure' => true, 'httponly' => true, 'samesite' => 'Lax']);
        }
    }

    private function botLink(): string
    {
        return TELEGRAM_BOT === '' ? ''
            : '<a class="btn" href="' . e('tg://resolve?domain=' . rawurlencode(TELEGRAM_BOT)) . '">باز کردن ربات</a>';
    }

    /** دکمه و متن دستور؛ study.js پارامتر start را پر می‌کند */
    private function sendBlock(string $label): string
    {
        if (TELEGRAM_BOT === '') {
            return '<p class="dim">ارتباط با ربات هنوز تنظیم نشده.</p>';
        }
        return '<a class="btn" id="send" data-bot="' . e(TELEGRAM_BOT) . '">' . e($label) . '</a>'
            . '<p class="dim">فیلترشکن را روشن کن. اگر باز نشد، این متن را در ربات @' . e(TELEGRAM_BOT) . ' بفرست:</p>'
            . '<p class="code" dir="ltr" id="command">—</p>';
    }

    private function layout(string $title, string $page, string $body): void
    {
        header('Cache-Control: no-store');
        header("Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'");
        $path = static fn (string $file): string => (string) parse_url(asset($file), PHP_URL_PATH);
        $nav = '';
        foreach (['/' => 'خانه', '/study/timer' => 'تایمر', '/study/goal' => 'هدف ماه', '/study/report' => 'کارنامه', '/bots' => 'ربات‌ها'] as $to => $name) {
            $nav .= '<a href="' . e(url($to)) . '">' . $name . '</a>';
        }
        echo '<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="UTF-8">'
            . '<meta name="viewport" content="width=device-width, initial-scale=1.0"><meta name="robots" content="noindex">'
            . '<meta name="referrer" content="same-origin"><title>' . e($title) . ' | SWMC</title><style>'
            . '@font-face{font-family:Vazirmatn;src:url("' . e($path('fonts/Vazirmatn-Regular.ttf')) . '")}'
            . '*{box-sizing:border-box}body{font-family:Vazirmatn,Tahoma,sans-serif;background:#131c17;color:#eee8da;margin:0;line-height:2}'
            . 'main{max-width:420px;margin:16px auto;padding:20px;background:#1b2821;border:1px solid #45372a;border-top:3px solid #dcb27c;border-radius:12px;text-align:center}'
            . 'nav{display:flex;gap:14px;justify-content:center;flex-wrap:wrap;font-size:13px}a{color:#93cfa4;text-decoration:none}h1{font-size:19px}h2{font-size:15px}'
            . '.dim{color:#a9b0a3;font-size:12px}.price{color:#dcb27c;font-weight:800}.clock{font-size:44px;margin:8px 0;font-variant-numeric:tabular-nums}'
            . '.row{display:flex;gap:8px}label{display:block;text-align:right;font-size:13px;margin:10px 0}'
            . 'input{width:100%;font:inherit;background:#131c17;color:#eee8da;border:1px solid #45372a;border-radius:8px;padding:6px 10px}'
            . '.btn{display:block;width:100%;background:#93cfa4;color:#131c17;border:0;border-radius:8px;padding:10px;margin:8px 0;font:inherit;font-weight:700;cursor:pointer}'
            . '.btn.alt{background:#45372a;color:#eee8da}.btn:not([href])[id=send]{opacity:.5}'
            . '.code{user-select:all;background:#131c17;border:1px dashed #45372a;border-radius:8px;padding:8px;font-family:monospace}'
            . '.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.stats div{background:#131c17;border-radius:8px;padding:8px}.stats strong{display:block;font-size:20px;color:#dcb27c}.stats span{font-size:11px;color:#a9b0a3}'
            . '.bars{display:flex;align-items:flex-end;gap:4px;height:100px}.bars i{flex:1;min-height:2px;background:#93cfa4;border-radius:3px 3px 0 0}'
            . '.track{height:8px;background:#131c17;border-radius:4px}.track b{display:block;height:100%;background:#93cfa4;border-radius:4px}'
            . '</style></head><body><main><nav>' . $nav . '</nav><h1>' . e($title) . '</h1>' . $body . '</main>'
            . ($page !== '' ? '<script src="' . e($path('js/study.js')) . '" data-page="' . $page . '"></script>' : '')
            . '</body></html>';
    }
}
