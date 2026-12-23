<?php
// قیمت‌ها در BotPayController::PRICES (botpay.php) تعریف شده‌اند
$bots = [
    ['study', 'ربات مطالعه و رتبه‌بندی', BotPayController::PRICES['study'], 'برای مشاور، نمایندهٔ کلاس و گروه‌های مطالعه.',
        ['ثبت گزارش روزانه و آمار نموداردار', 'رتبه‌بندی، استریک و هدف ماهانه', 'کوییز گروهی با بانک سؤال خودتان', 'کانال اجباری، پیام همگانی و خروجی اکسل']],
    ['shop', 'ربات فروشگاهی و مینی‌اپ', BotPayController::PRICES['shop'], 'برای فروشنده‌های تلگرام و اینستاگرام.',
        ['ویترین با تنوع رنگ و سایز', 'سبد خرید مشترک چت و مینی‌اپ', 'کارت‌به‌کارت، کد تخفیف و پیگیری سفارش', 'گزارش فروش، موجودی و بک‌آپ']],
    ['uploader', 'کتابخانهٔ آپلودی هوشمند', BotPayController::PRICES['uploader'], 'برای اشتراک مرتب فایل و جزوه.',
        ['پوشه‌های تو‌در‌تو و جستجو', 'عضویت اجباری و جلوگیری از فوروارد', 'حذف خودکار و ادمین با دسترسی محدود', 'آمار، پیام همگانی و بک‌آپ']],
];
// بدون TELEGRAM_BOT دکمه‌ها به پشتیبانی می‌روند
$link = fn (string $key) => TELEGRAM_BOT !== ''
    ? 'tg://resolve?domain=' . rawurlencode(TELEGRAM_BOT) . '&start=p_' . $key
    : 'tg://resolve?domain=SWMCADMIN';
?>
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ربات‌های تلگرام | SWMC</title>
<meta name="description" content="ربات تلگرام مطالعه، فروشگاه و کتابخانهٔ فایل با اشتراک یک‌ساله.">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css">
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Vazirmatn',Tahoma,sans-serif;background:#131c17;color:#eee8da;line-height:1.9;font-size:14px}
main{max-width:1040px;margin:auto;padding:18px;display:grid;gap:22px}
a{color:#93cfa4;text-decoration:none}:focus-visible{outline:2px solid #dcb27c;outline-offset:2px}
nav{display:flex;gap:18px;flex-wrap:wrap}h1{font-size:clamp(24px,5vw,38px);line-height:1.5}h2{font-size:17px}
.dim{color:#a9b0a3}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.card{background:#1b2821;border:1px solid #45372a;border-top:3px solid #dcb27c;border-radius:12px;padding:18px;display:flex;flex-direction:column;gap:10px}
ul,ol{padding-inline-start:20px}.price{font-size:20px;font-weight:800;color:#dcb27c;margin-top:auto}
.btn{background:#93cfa4;color:#131c17;border-radius:8px;padding:8px 18px;font-weight:700;text-align:center}
.box{background:#272019;border:1px solid #45372a;border-radius:12px;padding:18px}
</style>
</head>
<body><main>
<nav><a href="<?php echo url('/'); ?>">خانه</a><a href="<?php echo url('/webinars'); ?>">وبینارها</a><a href="<?php echo url('/products'); ?>">محصولات</a><a href="<?php echo url('/study/timer'); ?>">ابزار مطالعه</a><?php if (Session::isAuthenticated()): ?><a href="<?php echo url('/botpay/mine'); ?>">ربات‌های من</a><?php endif; ?></nav>
<header>
    <h1>ربات تلگرام خودت را داشته باش</h1>
    <p class="dim">ربات با نام خودت ساخته می‌شود و از داخل تلگرام مدیریتش می‌کنی.</p>
</header>
<section class="grid">
<?php foreach ($bots as [$key, $title, $price, $fit, $features]): ?>
    <article class="card">
        <h2><?php echo e($title); ?></h2>
        <p class="dim"><?php echo e($fit); ?></p>
        <ul><?php foreach ($features as $f): ?><li><?php echo e($f); ?></li><?php endforeach; ?></ul>
        <p class="price"><?php echo number_format($price); ?> تومان <small class="dim">سالانه</small></p>
        <?php if (BotPayController::siteSalesEnabled()): ?><a class="btn" href="<?php echo url('/botpay/buy') . '?p=' . e($key); ?>">خرید از سایت</a><?php endif; ?>
        <a class="btn" href="<?php echo e($link('bot_' . $key)); ?>">خرید در تلگرام</a>
    </article>
<?php endforeach; ?>
</section>
<section class="box">
    <h2>مراحل خرید</h2>
    <ol>
        <li><b>خرید از سایت:</b> پرداخت کن، دکمهٔ «فعال‌سازی در تلگرام» را بزن و توکن را داخل ربات بفرست. یا مستقیم در تلگرام بخر (دکمه‌ی تلگرام برنامه‌ی تلگرام را باز می‌کند؛ فیلترشکن یا پروکسی روشن باشد):</li>
        <li>در تلگرام از @BotFather یک ربات بساز و توکنش را بردار.</li>
        <li>در ربات اصلی، «ساخت ربات من» را باز کن و محصول را انتخاب کن.</li>
        <li>آنلاین (درگاه بانکی)، از کیف پول یا کارت‌به‌کارت پرداخت کن. توکن را فقط داخل ربات بفرست.</li>
    </ol>
    <p><a href="<?php echo asset('docs/bot-terms.pdf'); ?>" target="_blank">قرارداد و حریم خصوصی</a></p>
</section>
<section class="box">
    <h2>مرکز آزمون</h2>
    <p class="dim">آزمون آزمایشی داخل مینی‌اپ تلگرام.</p>
    <a href="<?php echo e($link('exam')); ?>" target="_blank" rel="noopener">رفتن به مرکز آزمون</a>
</section>
</main><?php echo BotPayController::banner(); ?>
</body></html>
