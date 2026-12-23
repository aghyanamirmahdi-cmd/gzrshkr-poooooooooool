<?php

/**
 * botpay.php — پرداخت آنلاین سفارش‌هایی که داخل ربات تلگرام ثبت می‌شوند
 *
 * ربات یک لینک امضاشده می‌سازد ← این صفحه امضا را بررسی می‌کند ← درگاه سامان
 * ← تأیید تراکنش ← دکمهٔ «بازگشت به ربات» با کد امضاشده ← ربات محصول را تحویل می‌دهد.
 *
 * خرید از داخل ربات حساب سایت لازم ندارد و توکن ربات هیچ‌وقت به سایت نمی‌رسد.
 *
 * خرید از خود سایت (/bots): کاربرِ واردشده پرداخت می‌کند ← «کد فعال‌سازی» امضاشده
 * ← /start act_... در ربات ← ربات توکن را می‌گیرد و ربات را می‌سازد.
 * تأیید پرداخت فقط با پاسخ وب‌سرویس بانک است (مقدار State مرورگر کافی نیست).
 */

declare(strict_types=1);

class BotPayController extends Controller
{
    /** قیمت خرید از سایت (تومان)؛ با «تنظیمات فروش ربات» در ربات یکی باشد */
    public const PRICES = ['study' => 450000, 'shop' => 650000, 'uploader' => 350000];

    private const PRODUCTS = [
        'study'    => 'ربات مطالعه و رتبه‌بندی',
        'shop'     => 'ربات فروشگاهی و مینی‌اپ',
        'uploader' => 'کتابخانهٔ آپلودی هوشمند',
    ];

    public static function siteSalesEnabled(): bool
    {
        return strlen(BOT_PAY_SECRET) >= 32 && TELEGRAM_BOT !== '';
    }

    /** بررسی امضا با کلید فعلی، و هنگام تعویض کلید با کلید قبلی */
    private static function verifySig(string $msg, string $sig, int $len = 64): bool
    {
        foreach ([BOT_PAY_SECRET, BOT_PAY_SECRET_OLD] as $key) {
            if (strlen($key) >= 32 && hash_equals(substr(hash_hmac('sha256', $msg, $key), 0, $len), $sig)) {
                return true;
            }
        }
        return false;
    }

    /** فاکتور خرید از سایت (GET) و رفتن به درگاه (POST) */
    public function buy(): void
    {
        $product = (string) ($this->request->isPost() ? $this->request->post('p', '') : $this->request->get('p', ''));
        if (!self::siteSalesEnabled() || !isset(self::PRICES[$product])) {
            $this->page('در دسترس نیست', 'خرید از سایت فعلاً فعال نیست. از داخل ربات تلگرام خرید کن.');
            return;
        }
        if (!Session::isAuthenticated()) {
            $this->layout('اول وارد حساب شو', '<p>کد فعال‌سازی در حساب سایت تو ذخیره می‌شود.</p>'
                . '<a class="btn" href="' . e(url('/login')) . '">ورود</a>'
                . '<p><a href="' . e(url('/register')) . '">ثبت‌نام</a> · بعد از ورود دوباره به صفحهٔ ربات‌ها برگرد.</p>');
            return;
        }
        if (!$this->request->isPost()) {
            $this->layout('خرید ربات', '<p>' . e(self::PRODUCTS[$product]) . '</p>'
                . '<p class="price">' . number_format(self::PRICES[$product]) . ' تومان</p>'
                . '<p class="dim">اشتراک یک‌ساله. بعد از پرداخت کد فعال‌سازی می‌گیری.</p>'
                . '<form method="post" action="' . e(url('/botpay/buy')) . '">'
                . '<input type="hidden" name="csrf_token" value="' . e(Session::getCsrfToken()) . '">'
                . '<input type="hidden" name="p" value="' . e($product) . '">'
                . '<button class="btn" type="submit">پرداخت با درگاه بانکی</button></form>'
                . '<p class="dim">با پرداخت، <a href="' . e(asset('docs/bot-terms.pdf')) . '" target="_blank">قرارداد و حریم خصوصی</a> را می‌پذیری.</p>');
            return;
        }
        $this->requireCsrf();
        $this->ensureTable();
        $db = Database::getInstance();
        $userId = (int) Session::getUserId();
        $row = $db->fetchOne(
            "SELECT * FROM bot_payments WHERE user_id = ? AND product = ? AND status IN ('pending','failed') ORDER BY id DESC LIMIT 1",
            [$userId, $product]
        );
        if ($row) {
            $db->execute('UPDATE bot_payments SET amount_toman = ?, main_bot = ? WHERE id = ?', [self::PRICES[$product], TELEGRAM_BOT, $row['id']]);
            $row['amount_toman'] = self::PRICES[$product];
        } else {
            $ref = 'w-' . bin2hex(random_bytes(12));
            $db->execute(
                'INSERT INTO bot_payments (order_ref, tg_user_id, user_id, act_nonce, product, main_bot, amount_toman, created_at)
                 VALUES (?, 0, ?, ?, ?, ?, ?, ?)',
                [$ref, $userId, bin2hex(random_bytes(4)), $product, TELEGRAM_BOT, self::PRICES[$product], date('Y-m-d H:i:s')]
            );
            $row = $db->fetchOne('SELECT * FROM bot_payments WHERE order_ref = ?', [$ref]);
        }
        $this->toBank($row);
    }

    private const COOKIE = 'botpay_';
    private const KEEP = 30 * 86400;

    /** این مرورگر فاکتور را به یاد می‌سپارد تا دکمهٔ «تکمیل خرید» گم نشود */
    private function remember(int $id): void
    {
        $value = substr(hash_hmac('sha256', "dev|$id", BOT_PAY_SECRET), 0, 32);
        $_COOKIE[self::COOKIE . $id] = $value;
        if (!headers_sent()) {
            setcookie(self::COOKIE . $id, $value, [
                'expires' => time() + self::KEEP, 'path' => '/', 'secure' => true, 'httponly' => true, 'samesite' => 'Lax',
            ]);
        }
    }

    /** فاکتورهای پرداخت‌شده (یا در انتظار تأیید بانک) که این مرورگر به یاد دارد */
    private static function remembered(): array
    {
        $ids = [];
        foreach ($_COOKIE as $name => $value) {
            if (preg_match('/^' . self::COOKIE . '(\d{1,10})$/', (string) $name, $m) && is_string($value)
                && self::verifySig('dev|' . $m[1], $value, 32)) {
                $ids[] = (int) $m[1];
            }
        }
        rsort($ids);
        $ids = array_slice($ids, 0, 10);
        if (!$ids) {
            return [];
        }
        $marks = implode(',', array_fill(0, count($ids), '?'));
        return Database::getInstance()->fetchAll(
            "SELECT * FROM bot_payments WHERE id IN ($marks) AND status IN ('paid','verifying') AND delivered_at IS NULL
             ORDER BY id DESC", $ids
        );
    }

    /** نوار پایین صفحه‌های سایت؛ هیچ‌وقت نباید خودِ صفحه را خراب کند */
    public static function banner(): string
    {
        try {
            if (!self::remembered()) {
                return '';
            }
        } catch (Throwable $e) {
            error_log('[BOTPAY] banner: ' . $e->getMessage());
            return '';
        }
        return '<a href="' . e(url('/botpay/mine')) . '" style="position:fixed;bottom:12px;left:12px;right:12px;margin:auto;max-width:420px;'
            . 'z-index:99999;background:#93cfa4;color:#131c17;border-radius:10px;padding:12px;text-align:center;font-weight:700;'
            . 'text-decoration:none;box-shadow:0 4px 18px rgba(0,0,0,.35)">🧾 خرید ربات داری — تکمیل خرید</a>';
    }

    /** خریدهای ربات کاربر و کدهای فعال‌سازی */
    public function mine(): void
    {
        // «انجام شد»: فقط یادآوریِ همین مرورگر پاک می‌شود (کلید k همان مقدار کوکی است)
        $hide = (int) $this->request->get('hide', 0);
        $key = (string) $this->request->get('k', '');
        if ($hide > 0 && $key !== '' && hash_equals((string) ($_COOKIE[self::COOKIE . $hide] ?? ''), $key)) {
            setcookie(self::COOKIE . $hide, '', ['expires' => 1, 'path' => '/', 'secure' => true, 'httponly' => true, 'samesite' => 'Lax']);
            unset($_COOKIE[self::COOKIE . $hide]);
        }
        $this->ensureTable();
        $userId = Session::isAuthenticated() ? (int) Session::getUserId() : 0;
        $remembered = self::remembered();
        if (!$userId && !$remembered) {
            $this->redirect(url('/login'));
            return;
        }
        $rows = $userId ? Database::getInstance()->fetchAll(
            "SELECT * FROM bot_payments WHERE user_id = ? AND status IN ('paid','verifying') ORDER BY id DESC",
            [$userId]
        ) : [];
        $body = '';
        $needLogin = false;
        // خریدهای داخل ربات حساب سایت ندارند و فقط از روی همین مرورگر پیدا می‌شوند
        foreach ($remembered as $row) {
            if ($row['user_id'] !== null) {
                $needLogin = $needLogin || !$userId;
                continue;
            }
            $body .= '<hr><p>' . e(self::PRODUCTS[$row['product']] ?? $row['product']) . ' · کد پیگیری ' . (int) $row['id'] . '</p>';
            if ($row['status'] === 'paid') {
                [$oid, $code] = $this->paidCode($row);
                $body .= $this->botButtons((string) $row['main_bot'], 'pay_' . $oid . '_' . $code, 'تکمیل خرید در ربات')
                    . '<p class="dim">اگر ربات را تحویل گرفته‌ای: <a href="' . e(url('/botpay/mine') . '?hide=' . (int) $row['id']
                    . '&k=' . rawurlencode((string) $_COOKIE[self::COOKIE . $row['id']])) . '">پنهان کن</a></p>';
            } else {
                $body .= $this->retryForm($row, (string) $row['ref_num']);
            }
        }
        foreach ($rows as $row) {
            $body .= '<hr><p>' . e(self::PRODUCTS[$row['product']] ?? $row['product']) . '</p>';
            $body .= $row['status'] === 'paid'
                ? $this->activationBlock($row)
                : $this->retryForm($row, (string) $row['ref_num']);
        }
        if ($needLogin) {
            $body .= '<hr><p>برای تکمیل خریدی که از سایت کرده‌ای وارد حسابت شو.</p><a class="btn" href="' . e(url('/login')) . '">ورود</a>';
        }
        $this->layout('ربات‌های من', ($body ?: '<p>خرید ناتمامی نداری.</p>')
            . '<p><a href="' . e(url('/bots')) . '">صفحهٔ ربات‌ها</a></p>');
    }

    /** نمایش فاکتور (لینکی که ربات می‌فرستد) */
    public function show(): void
    {
        $data = (string) $this->request->get('d', '');
        $sig = (string) $this->request->get('s', '');
        $order = $this->parseLink($data, $sig);
        if ($order === null) {
            $this->page('لینک نامعتبر', 'این لینک معتبر نیست. از داخل ربات دوباره «پرداخت آنلاین» را بزن.');
            return;
        }

        $row = $this->findOrCreate($order);
        if ($row['status'] === 'paid') {
            $this->paidPage($row);
            return;
        }
        // پرداخت انجام شده ولی پاسخ بانک نرسیده بود
        if ($row['status'] === 'verifying' && (int) $row['net_error'] === 1) {
            $this->settle($row, (string) $row['ref_num']);
            return;
        }
        if ($order['exp'] < time()) {
            $this->page('لینک منقضی شده', 'مهلت این فاکتور تمام شده. از داخل ربات یک فاکتور تازه بگیر.', $row);
            return;
        }

        $title = ($order['renew'] ? 'تمدید یک‌سالهٔ ' : 'خرید ') . self::PRODUCTS[$order['product']];
        $body = '<p>' . e($title) . '</p>'
            . ($order['bot'] !== '' ? '<p class="dim" dir="ltr">@' . e($order['bot']) . '</p>' : '')
            . '<p class="price">' . number_format((int) $row['amount_toman']) . ' تومان</p>'
            . '<form method="post" action="' . e(url('/botpay/pay')) . '">'
            . '<input type="hidden" name="d" value="' . e($data) . '">'
            . '<input type="hidden" name="s" value="' . e($sig) . '">'
            . '<button class="btn" type="submit">پرداخت با درگاه بانکی</button></form>'
            . '<p class="dim">با پرداخت، <a href="' . e(asset('docs/bot-terms.pdf')) . '" target="_blank">قرارداد و حریم خصوصی</a> را می‌پذیری.</p>';
        $this->layout('پرداخت سفارش ربات', $body);
    }

    /** دریافت توکن بانک و انتقال به درگاه */
    public function pay(): void
    {
        $order = $this->parseLink((string) $this->request->post('d', ''), (string) $this->request->post('s', ''));
        if ($order === null || $order['exp'] < time()) {
            $this->page('لینک نامعتبر', 'از داخل ربات یک فاکتور تازه بگیر.');
            return;
        }
        $row = $this->findOrCreate($order);
        if ($row['status'] === 'paid') {
            $this->paidPage($row);
            return;
        }

        $this->toBank($row);
    }

    private function toBank(array $row): void
    {
        $resNum = $this->resNum((int) $row['id']);
        $result = $this->postJson(SAMAN_API_URL, [
            'Action'      => 'Token',
            'TerminalId'  => SAMAN_MERCHANT_ID,
            'RedirectUrl' => BASE_URL . '/botpay/callback',
            'ResNum'      => $resNum,
            'Amount'      => (int) $row['amount_toman'] * 10, // درگاه ریال می‌گیرد
        ]);
        $token = (string) ($result['token'] ?? $result['Token'] ?? '');
        if ($token === '' || $token === '-1' || $token === '0') {
            error_log('[BOTPAY] token failed for #' . $row['id'] . ': ' . json_encode($result));
            $this->page('خطا در اتصال به بانک', 'درگاه بانک پاسخ نداد. چند دقیقه بعد دوباره تلاش کن.', $row);
            return;
        }
        $this->redirect(url('/payment/saman-gateway') . '?token=' . urlencode($token));
    }

    /** شمارهٔ رزرو امضادار: کسی نمی‌تواند با حدس شمارهٔ فاکتور، رسید یا کد دیگران را ببیند */
    private function resNum(int $id): string
    {
        $nonce = bin2hex(random_bytes(6));
        return "BOT$id-$nonce-" . substr(hash_hmac('sha256', "res|$id|$nonce", BOT_PAY_SECRET), 0, 16);
    }

    /** برگشت از بانک */
    public function callback(): void
    {
        $params = array_merge($_GET, $_POST);
        $resNum = is_string($params['ResNum'] ?? null) ? $params['ResNum'] : '';
        $refNum = is_string($params['RefNum'] ?? null) ? trim($params['RefNum']) : '';
        $state = is_string($params['State'] ?? null) ? strtoupper($params['State']) : '';

        $row = null;
        if (preg_match('/^BOT(\d{1,10})-([0-9a-f]{12})-([0-9a-f]{16})$/', $resNum, $m)
            && self::verifySig("res|$m[1]|$m[2]", $m[3], 16)) {
            $this->ensureTable();
            $row = Database::getInstance()->fetchOne('SELECT * FROM bot_payments WHERE id = ?', [(int) $m[1]]);
        }
        if (!$row) {
            $this->page('فاکتور پیدا نشد', 'اگر مبلغی از حسابت کم شده، بانک حداکثر تا ۷۲ ساعت برمی‌گرداند.');
            return;
        }
        if ($row['status'] === 'paid') {
            $this->paidReplay($row);
            return;
        }
        if ($state !== 'OK' || $refNum === '' || strlen($refNum) > 100) {
            $this->page('پرداخت انجام نشد', 'پرداخت لغو شد یا ناموفق بود. از داخل ربات دوباره تلاش کن.', $row);
            return;
        }
        $this->settle($row, $refNum);
    }

    /** تأیید تراکنش با بانک و ثبت پرداخت */
    private function settle(array $row, string $refNum): void
    {
        $db = Database::getInstance();
        $id = (int) $row['id'];

        // هر رسید بانکی فقط یک‌بار (هم در فاکتورهای ربات، هم در فروش خود سایت)
        $used = $db->fetchOne('SELECT id FROM bot_payments WHERE ref_num = ? AND id <> ?', [$refNum, $id])
            ?: $db->fetchOne('SELECT id FROM payments WHERE transaction_id = ?', [$refNum]);
        if ($used) {
            error_log("[BOTPAY] reused RefNum on #$id");
            $this->page('رسید تکراری', 'این رسید بانکی قبلاً استفاده شده است.', $row);
            return;
        }
        // اگر کاربر صفحه را ببندد، ثبت نتیجهٔ بانک نیمه‌کاره نماند
        ignore_user_abort(true);
        // «پاسخ نرسیده» فقط برای همان رسید معتبر است (ترتیب SET مهم است: net_error قبل از ref_num)
        $retrySame = (int) $row['net_error'] === 1 && (string) $row['ref_num'] === $refNum;
        $db->execute(
            "UPDATE bot_payments SET net_error = IF(ref_num = ?, net_error, 0), ref_num = ?, status = 'verifying'
             WHERE id = ? AND status <> 'paid'",
            [$refNum, $refNum, $id]
        );

        $result = $this->postJson(SAMAN_VERIFY_URL, [
            'RefNum'         => $refNum,
            'TerminalNumber' => (int) SAMAN_MERCHANT_ID,
        ]);
        if ($result === null) { // بانک در دسترس نبود؛ دوباره قابل تلاش است
            $db->execute('UPDATE bot_payments SET net_error = 1 WHERE id = ?', [$id]);
            $this->remember($id);
            $this->layout('در انتظار تأیید بانک', '<p>ارتباط با بانک برقرار نشد. چند لحظه بعد دکمه را بزن.</p>'
                . $this->retryForm($row, $refNum) . '<p class="dim">کد پیگیری: ' . $id . '</p>');
            return;
        }

        $code = (int) ($result['ResultCode'] ?? -999);
        $detail = is_array($result['TransactionDetail'] ?? null) ? $result['TransactionDetail'] : [];
        // کد ۲ (درخواست تکراری) فقط وقتی پذیرفته است که تلاش قبلیِ خودمان بی‌پاسخ مانده بود
        $ok = ($code === 0 || ($code === 2 && $retrySame))
            && ($result['Success'] ?? false) === true
            && (int) ($detail['OrginalAmount'] ?? -1) === (int) $row['amount_toman'] * 10
            && (string) ($detail['TerminalNumber'] ?? '') === (string) SAMAN_MERCHANT_ID;

        if (!$ok) {
            error_log("[BOTPAY] verify rejected #$id: " . json_encode($result, JSON_UNESCAPED_UNICODE));
            // فقط همین رسید رد می‌شود؛ درخواست همزمانِ دیگر خراب نشود
            $db->execute("UPDATE bot_payments SET status = 'failed', ref_num = NULL, net_error = 0 WHERE id = ? AND ref_num = ? AND status <> 'paid'", [$id, $refNum]);
            $fresh = $db->fetchOne('SELECT * FROM bot_payments WHERE id = ?', [$id]);
            if ($fresh && $fresh['status'] === 'paid') {
                $this->paidReplay($fresh);   // درخواست همزمان زودتر تأیید کرده
                return;
            }
            $this->page('پرداخت تأیید نشد', 'بانک این تراکنش را تأیید نکرد. اگر مبلغی کم شده، حداکثر تا ۷۲ ساعت برمی‌گردد.', $row);
            return;
        }

        $db->execute(
            "UPDATE bot_payments SET status = 'paid', ref_num = ?, rrn = ?, card_mask = ?, paid_at = ? WHERE id = ? AND status <> 'paid'",
            [$refNum, (string) ($detail['RRN'] ?? ''), (string) ($detail['MaskedPan'] ?? ''), date('Y-m-d H:i:s'), $id]
        );
        $this->paidPage($db->fetchOne('SELECT * FROM bot_payments WHERE id = ?', [$id]));
    }

    /**
     * فاکتوری که قبلاً پرداخت شده: تکرار آدرس برگشت بانک نباید کد فعال‌سازی خرید سایت را
     * به غیرِ صاحب حساب نشان دهد (کد خرید داخل ربات فقط برای همان کاربر تلگرام کار می‌کند).
     */
    private function paidReplay(array $row): void
    {
        if ($row['user_id'] !== null
            && (!Session::isAuthenticated() || (int) Session::getUserId() !== (int) $row['user_id'])) {
            $this->layout('پرداخت ثبت شده ✅', '<p>کد فعال‌سازی فقط در حساب خریدار نشان داده می‌شود.</p>'
                . '<a class="btn" href="' . e(url('/botpay/mine')) . '">ربات‌های من</a>');
            return;
        }
        $this->paidPage($row);
    }

    private function retryForm(array $row, string $refNum): string
    {
        return '<form method="post" action="' . e(url('/botpay/callback')) . '">'
            . '<input type="hidden" name="State" value="OK">'
            . '<input type="hidden" name="ResNum" value="' . e($this->resNum((int) $row['id'])) . '">'
            . '<input type="hidden" name="RefNum" value="' . e($refNum) . '">'
            . '<button class="btn" type="submit">بررسی دوباره</button></form>';
    }

    /** دکمه و متن کد فعال‌سازی خرید سایت: act_<id>_<محصول>_<nonce>_<امضا> (حداکثر ۶۴ نویسه) */
    private function activationBlock(array $row): string
    {
        $msg = (int) $row['id'] . '_' . ['study' => 's', 'shop' => 'h', 'uploader' => 'u'][$row['product']] . '_' . $row['act_nonce'];
        $code = 'act_' . $msg . '_' . substr(hash_hmac('sha256', 'act|' . $msg, BOT_PAY_SECRET), 0, 32);
        return $this->botButtons((string) $row['main_bot'], $code, 'فعال‌سازی در تلگرام');
    }

    /**
     * t.me در ایران فیلتر است و کاربر برای بانک معمولاً فیلترشکن را خاموش کرده؛
     * پس دکمهٔ اصلی خود برنامهٔ تلگرام را باز می‌کند (tg://) و متن دستور هم همیشه هست.
     */
    private function botButtons(string $bot, string $start, string $label): string
    {
        $q = rawurlencode($bot);
        return '<a class="btn" href="' . e('tg://resolve?domain=' . $q . '&start=' . $start) . '">' . e($label) . '</a>'
            . '<p class="dim">فیلترشکن (یا پروکسی تلگرام) را روشن کن و دکمه را بزن.</p>'
            . '<p class="dim">اگر باز نشد، این متن را کپی کن و در ربات @' . e($bot) . ' بفرست:</p>'
            . '<p class="code" dir="ltr">/start ' . e($start) . '</p>'
            . '<p class="dim"><a href="' . e('https://t.me/' . $q . '?start=' . $start) . '" rel="noreferrer">لینک جایگزین (t.me)</a></p>';
    }

    /** [شمارهٔ سفارش ربات، کد امضاشدهٔ تحویل] */
    private function paidCode(array $row): array
    {
        [$oid, $nonce] = explode('-', $row['order_ref'], 2);
        $msg = "paid|$oid|$nonce|{$row['tg_user_id']}|{$row['amount_toman']}";
        return [$oid, substr(hash_hmac('sha256', $msg, BOT_PAY_SECRET), 0, 32)];
    }

    private function paidPage(array $row): void
    {
        $this->remember((int) $row['id']);
        if ($row['user_id'] !== null) {
            $this->layout('پرداخت موفق ✅', '<p>' . e(self::PRODUCTS[$row['product']]) . '</p>'
                . '<p>کد فعال‌سازی <b>یک‌بارمصرف</b> است؛ آن را به کسی نده.</p>' . $this->activationBlock($row)
                . '<p class="dim">کد پیگیری: ' . (int) $row['id'] . ' · همیشه در <a href="' . e(url('/botpay/mine')) . '">ربات‌های من</a> هست.</p>');
            return;
        }
        [$oid, $code] = $this->paidCode($row);
        $this->layout('پرداخت موفق ✅', '<p>پرداخت ثبت شد. <b>برای تحویل، دکمهٔ زیر را بزن.</b></p>'
            . $this->botButtons((string) $row['main_bot'], 'pay_' . $oid . '_' . $code, 'بازگشت به ربات و تحویل')
            . '<p class="dim">کد پیگیری: ' . (int) $row['id']
            . ($row['rrn'] ? ' · شمارهٔ مرجع: ' . e($row['rrn']) : '') . '</p>');
    }

    /** بررسی امضای لینک ربات: oid.nonce.uid.amount.product.exp.renew.childbot.mainbot */
    private function parseLink(string $data, string $sig): ?array
    {
        if (strlen(BOT_PAY_SECRET) < 32 || $data === '' || strlen($data) > 200
            || !self::verifySig('req|' . $data, $sig)) {
            return null;
        }
        $re = '/^(\d{1,10})\.([0-9a-f]{12})\.(\d{1,19})\.(\d{4,9})\.(study|shop|uploader)\.(\d{9,11})\.([01])\.([A-Za-z0-9_]{0,40})\.([A-Za-z0-9_]{3,40})$/';
        if (!preg_match($re, $data, $m)) {
            return null;
        }
        return [
            'ref' => $m[1] . '-' . $m[2], 'uid' => $m[3], 'amount' => (int) $m[4], 'product' => $m[5],
            'exp' => (int) $m[6], 'renew' => (int) $m[7], 'bot' => $m[8], 'main_bot' => $m[9],
        ];
    }

    private function findOrCreate(array $o): array
    {
        $this->ensureTable();
        $db = Database::getInstance();
        $db->execute(
            'INSERT IGNORE INTO bot_payments (order_ref, tg_user_id, product, is_renew, bot_username, main_bot, amount_toman, created_at)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            [$o['ref'], $o['uid'], $o['product'], $o['renew'], $o['bot'], $o['main_bot'], $o['amount'], date('Y-m-d H:i:s')]
        );
        return $db->fetchOne('SELECT * FROM bot_payments WHERE order_ref = ?', [$o['ref']]);
    }

    private function ensureTable(): void
    {
        ensure_bot_payments_table();
    }

    /** null یعنی پاسخی از بانک نرسید */
    private function postJson(string $url, array $payload): ?array
    {
        $ch = curl_init($url);
        curl_setopt_array($ch, [
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_POST           => true,
            CURLOPT_POSTFIELDS     => json_encode($payload),
            CURLOPT_HTTPHEADER     => ['Content-Type: application/json', 'Accept: application/json'],
            CURLOPT_TIMEOUT        => 30,
        ]);
        $response = curl_exec($ch);
        if ($response === false) {
            error_log('[BOTPAY] curl error: ' . curl_error($ch));
            curl_close($ch);
            return null;
        }
        curl_close($ch);
        $result = json_decode((string) $response, true);
        return is_array($result) ? $result : null;
    }

    private function page(string $title, string $message, ?array $row = null): void
    {
        $back = $row ? '<a class="btn" href="tg://resolve?domain=' . e(rawurlencode($row['main_bot'])) . '">بازگشت به ربات</a>' : '';
        $this->layout($title, '<p>' . e($message) . '</p>' . $back);
    }

    private function layout(string $title, string $body): void
    {
        header('Cache-Control: no-store');
        // این صفحه‌ها اسکریپت و منبع بیرونی ندارند
        header("Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'");
        echo '<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="UTF-8">'
            . '<meta name="viewport" content="width=device-width, initial-scale=1.0"><meta name="robots" content="noindex">'
            . '<meta name="referrer" content="same-origin">'
            . '<title>' . e($title) . '</title><style>'
            . 'body{font-family:Vazirmatn,Tahoma,sans-serif;background:#131c17;color:#eee8da;margin:0;min-height:100vh;display:grid;place-items:center;line-height:2}'
            . 'main{background:#1b2821;border:1px solid #45372a;border-top:3px solid #dcb27c;border-radius:12px;padding:24px;margin:16px;max-width:380px;text-align:center}'
            . 'h1{font-size:19px}a{color:#93cfa4}.dim{color:#a9b0a3;font-size:12px}.code{user-select:all;overflow-wrap:anywhere;background:#131c17;border:1px dashed #45372a;border-radius:8px;padding:8px;font-family:monospace;font-size:13px}.price{font-size:22px;font-weight:800;color:#dcb27c}'
            . '.btn{display:block;width:100%;box-sizing:border-box;background:#93cfa4;color:#131c17;border:0;border-radius:8px;padding:10px;font:inherit;font-weight:700;text-decoration:none;cursor:pointer}'
            . '</style></head><body><main><h1>' . e($title) . '</h1>' . $body . '</main></body></html>';
    }
}

/**
 * POST /api/bot/sync — ربات پرداخت‌های تأییدشده را می‌پرسد و تحویل‌شده‌ها را اعلام می‌کند.
 * بدون نشست و کوکی؛ درخواست و پاسخ با کلیدی جدا (مشتق از BOT_PAY_SECRET) امضا می‌شوند.
 */
class BotSyncApi
{
    private const WINDOW = 300;

    public static function matches(): bool
    {
        return str_ends_with(rtrim((string) parse_url($_SERVER['REQUEST_URI'] ?? '', PHP_URL_PATH), '/'), '/api/bot/sync');
    }

    public static function handle(): void
    {
        [$status, $body, $headers] = self::process(
            (string) ($_SERVER['REQUEST_METHOD'] ?? ''),
            (string) file_get_contents('php://input', false, null, 0, 20000),
            (string) ($_SERVER['HTTP_X_BOT_TIME'] ?? ''),
            (string) ($_SERVER['HTTP_X_BOT_NONCE'] ?? ''),
            (string) ($_SERVER['HTTP_X_BOT_SIGN'] ?? '')
        );
        http_response_code($status);
        header('Content-Type: application/json; charset=UTF-8');
        header('Cache-Control: no-store');
        foreach ($headers as $line) {
            header($line);
        }
        echo $body;
    }

    /** @return array{int, string, string[]} */
    public static function process(string $method, string $raw, string $time, string $nonce, string $sign): array
    {
        $key = null;
        if ($method === 'POST' && preg_match('/^\d{9,11}$/', $time) && preg_match('/^[0-9a-f]{32}$/', $nonce)
            && abs(time() - (int) $time) <= self::WINDOW) {
            foreach ([BOT_PAY_SECRET, BOT_PAY_SECRET_OLD] as $secret) {
                if (strlen($secret) < 32) {
                    continue;
                }
                $candidate = hash_hmac('sha256', 'api-v1', $secret);
                if (hash_equals(hash_hmac('sha256', "req.$time.$nonce.$raw", $candidate), $sign)) {
                    $key = $candidate;
                    break;
                }
            }
        }
        if ($key === null) {
            return [401, '{"error":"unauthorized"}', []];
        }
        try {
            ensure_bot_payments_table();
            $db = Database::getInstance();
            $in = json_decode($raw, true);
            foreach (array_slice(is_array($in['ack'] ?? null) ? $in['ack'] : [], 0, 50) as $id) {
                $db->execute("UPDATE bot_payments SET delivered_at = ? WHERE id = ? AND status = 'paid' AND delivered_at IS NULL",
                    [date('Y-m-d H:i:s'), (int) $id]);
            }
            $paid = [];
            $rows = $db->fetchAll(
                "SELECT * FROM bot_payments WHERE status = 'paid' AND user_id IS NULL AND delivered_at IS NULL AND paid_at >= ?
                 ORDER BY id DESC LIMIT 20",
                [date('Y-m-d H:i:s', time() - 30 * 86400)]
            );
            foreach ($rows as $row) {
                [$oid, $n] = explode('-', $row['order_ref'], 2);
                $msg = "paid|$oid|$n|{$row['tg_user_id']}|{$row['amount_toman']}";
                $paid[] = ['id' => (int) $row['id'], 'oid' => (int) $oid, 'uid' => (int) $row['tg_user_id'],
                    'code' => substr(hash_hmac('sha256', $msg, BOT_PAY_SECRET), 0, 32)];
            }
            $body = (string) json_encode(['paid' => $paid]);
            return [200, $body, ['X-Site-Sign: ' . hash_hmac('sha256', "res.$nonce.$body", $key)]];
        } catch (Throwable $e) {
            error_log('[BOTSYNC] ' . $e->getMessage());
            return [500, '{"error":"server"}', []];
        }
    }
}

/** جدول پرداخت‌های ربات را در اولین استفاده می‌سازد */
function ensure_bot_payments_table(): void
{
    Database::getInstance()->execute("CREATE TABLE IF NOT EXISTS bot_payments (
        id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
        order_ref VARCHAR(40) NOT NULL UNIQUE,
        tg_user_id BIGINT NOT NULL,
        product VARCHAR(16) NOT NULL,
        is_renew TINYINT NOT NULL DEFAULT 0,
        bot_username VARCHAR(64) NOT NULL DEFAULT '',
        main_bot VARCHAR(64) NOT NULL,
        amount_toman BIGINT NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'pending',
        ref_num VARCHAR(100) NULL UNIQUE,
        rrn VARCHAR(40) NULL,
        card_mask VARCHAR(30) NULL,
        net_error TINYINT NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL,
        paid_at DATETIME NULL
    ) DEFAULT CHARSET=utf8mb4");
    // ستون‌های خرید از سایت (جدولِ ساخته‌شده در نسخهٔ قبل هم به‌روز می‌شود)
    if (!Database::getInstance()->fetchOne("SHOW COLUMNS FROM bot_payments LIKE 'user_id'")) {
        Database::getInstance()->execute("ALTER TABLE bot_payments ADD user_id INT NULL, ADD act_nonce VARCHAR(8) NULL, ADD INDEX (user_id)");
    }
    // زمانی که ربات تحویل را تأیید کرده (نوار «تکمیل خرید» دیگر نشان داده نمی‌شود)
    if (!Database::getInstance()->fetchOne("SHOW COLUMNS FROM bot_payments LIKE 'delivered_at'")) {
        Database::getInstance()->execute("ALTER TABLE bot_payments ADD delivered_at DATETIME NULL");
    }
}
