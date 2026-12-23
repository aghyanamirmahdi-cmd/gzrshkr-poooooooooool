<?php
/**
 * views/public/home.php
 * Landing Page با آمار واقعی و بهبود ریسپانسیو
 * نسخه: 2.1 - 2026-08-06
 */

$userName = isset($user) && is_array($user) ? ($user['name'] ?? 'کاربر') : 'کاربر';
$isLoggedIn = $isAuthenticated ?? false;
$role = Session::get('role');

$dashboardLink = $isLoggedIn ? (
    $role === 'admin' ? url('/admin/dashboard') :
    ($role === 'teacher' ? url('/teacher/dashboard') : url('/user/dashboard'))
) : url('/login');

// دریافت آمار واقعی
$totalStudents = $totalStudents ?? 0;
$totalWebinars = $totalWebinars ?? 0;
$totalTeachers = $totalTeachers ?? 0;
$satisfactionRate = $satisfactionRate ?? 0;
?>
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=yes">
    <meta name="csrf-token" content="<?php echo Session::getCsrfToken(); ?>">
    <title><?php echo htmlspecialchars($pageTitle ?? 'SWMC | Study With Mr Creator'); ?></title>
    <!-- Font Awesome -->
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
    <!-- Google Fonts (Vazirmatn) -->
    <link href="https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css" rel="stylesheet">
    <style>
:root{--forest:#131c17;--moss:#1b2821;--bark:#272019;--wood:#45372a;--neon:#93cfa4;--lamp:#dcb27c;--paper:#eee8da;--dim:#a9b0a3;--glow:0 4px 18px rgba(147,207,164,.18)}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Vazirmatn',Tahoma,sans-serif;background:var(--forest);color:var(--paper);line-height:1.9;overflow-x:hidden}
a{color:inherit;text-decoration:none}a:focus-visible,button:focus-visible{outline:2px solid var(--lamp);outline-offset:3px}
.container{max-width:1100px;margin:0 auto;padding:0 20px;width:100%}
.main-header{position:sticky;top:0;z-index:100;background:rgba(13,26,17,.95);border-bottom:1px solid var(--wood)}
.navbar{padding:0 20px;min-height:66px;display:flex;align-items:center}
.navbar-container{width:100%;max-width:1100px;margin:auto;display:flex;justify-content:space-between;align-items:center}
.navbar-brand{font-size:1.45rem;font-weight:900;color:var(--neon);text-shadow:var(--glow)}
.navbar-nav,.mobile-nav{list-style:none;display:flex;gap:22px}
.nav-link{color:var(--dim)}.nav-link:hover,.nav-link.active{color:var(--neon)}
.navbar-actions,.hero-buttons{display:flex;gap:10px;flex-wrap:wrap}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:8px 20px;border-radius:8px;font-weight:700}
.btn-lg{padding:12px 30px}
.btn-primary,.cta-banner .btn{background:var(--neon);color:var(--forest);box-shadow:var(--glow)}
.btn-outline-light{border:1px solid var(--wood);background:var(--bark)}
.btn-danger{border:1px solid #c9664f;color:#ff9d86}
.navbar-toggler{display:none;flex-direction:column;gap:5px;background:none;border:0;padding:8px}
.toggler-icon{width:26px;height:2px;background:var(--neon)}
.mobile-menu{display:none;padding:12px 20px 18px;border-top:1px solid var(--wood)}.mobile-menu.open{display:block}
.mobile-nav{flex-direction:column;gap:8px}
.hero{padding:clamp(40px,7vw,90px) 0 0;background:radial-gradient(ellipse at 25% 20%,rgba(234,184,111,.16),transparent 55%),var(--forest)}
.hero .container{display:grid;grid-template-columns:1.1fr 1fr;gap:40px;align-items:end}
.hero-content{padding-bottom:50px}
.hero h1{font-size:clamp(2.1rem,5.5vw,3.6rem);line-height:1.45;font-weight:900;margin-bottom:14px}
.hero p{color:var(--dim);max-width:460px;margin-bottom:26px}
.shelf{display:flex;align-items:flex-end;justify-content:center;gap:8px;padding:0 12px;border-bottom:16px solid var(--wood);border-radius:4px;min-height:270px}
.book{writing-mode:vertical-rl;width:54px;display:flex;align-items:center;justify-content:center;border:2px solid var(--neon);border-radius:6px 6px 0 0;background:var(--moss);font-weight:700;box-shadow:0 0 14px rgba(147,207,164,.35),inset 0 0 14px rgba(147,207,164,.15);transition:transform .2s}
.book.wood{border-color:var(--lamp);background:var(--bark);box-shadow:0 0 14px rgba(234,184,111,.3)}
a.book:hover{transform:translateY(-10px)}
.stats-banner{background:var(--bark);padding:18px 0}
.stats-grid{display:flex;justify-content:space-around;flex-wrap:wrap;gap:16px;text-align:center}
.stat-number{font-size:1.8rem;font-weight:900;color:var(--lamp)}
.features,.courses-section{padding:clamp(44px,7vw,80px) 0}
.courses-section.alt{background:var(--moss)}
.section-title{font-size:clamp(1.5rem,4vw,2.1rem);font-weight:900}
.section-subtitle{color:var(--dim);margin-bottom:28px}
.features-grid{display:grid;grid-template-columns:1fr 1fr;column-gap:40px}
.feature-card{display:flex;gap:18px;padding:22px 0;border-bottom:1px solid var(--wood)}
.feature-card .icon{font-size:1.5rem;color:var(--neon);text-shadow:var(--glow);width:34px;flex:none}
.feature-card p{color:var(--dim)}
.courses-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:20px}
.course-card{background:var(--bark);border:1px solid var(--wood);border-right:6px solid var(--neon);border-radius:6px 14px 14px 6px;display:flex;flex-direction:column;transition:box-shadow .2s}
.course-card:hover{box-shadow:var(--glow)}
.card-image{padding:20px 20px 0;font-size:1.6rem;color:var(--lamp)}
.card-body{padding:12px 20px 18px;flex:1;display:flex;flex-direction:column}
.card-title{font-weight:800;font-size:1.15rem}
.card-meta,.card-description{color:var(--dim);font-size:.9rem}.card-description{flex:1;margin:6px 0 14px}
.card-footer{display:flex;justify-content:space-between;align-items:center;gap:8px}
.card-price{color:var(--lamp);font-weight:800}
.card-btn{border:1px solid var(--neon);color:var(--neon);border-radius:8px;padding:4px 16px}
.empty-state{padding:30px;text-align:center;border:1px dashed var(--wood);border-radius:12px;color:var(--dim)}.empty-state .icon{display:none}
.cta-banner{padding:60px 0;text-align:center;background:radial-gradient(ellipse at top,rgba(234,184,111,.2),transparent 65%),var(--bark)}
.cta-banner p{color:var(--dim);margin-bottom:22px}
.main-footer{padding:40px 0 20px;border-top:1px solid var(--wood);text-align:center;color:var(--dim)}
.footer-links,.footer-social{display:flex;justify-content:center;flex-wrap:wrap;gap:20px;margin:16px 0}
.enamad-container img{max-width:120px;background:var(--paper);border-radius:10px;padding:6px}
@media(max-width:768px){.navbar-nav,.navbar-actions{display:none}.navbar-toggler{display:flex}.hero .container,.features-grid{grid-template-columns:1fr}.hero-content{padding-bottom:0}.shelf{min-height:240px;gap:5px}.book{width:46px}}
@media(min-width:769px){.mobile-menu{display:none!important}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}

/* compact */
body{font-size:.93rem;line-height:1.8}
.container,.navbar-container{max-width:960px}
.navbar{min-height:56px}.navbar-brand{font-size:1.2rem}
.btn{padding:6px 16px;font-size:.88rem}.btn-lg{padding:9px 22px;font-size:.95rem}
.hero{padding-top:36px}.hero .container{gap:28px}.hero-content{padding-bottom:30px}
.hero h1{font-size:clamp(1.6rem,4vw,2.4rem);margin-bottom:8px}.hero p{margin-bottom:18px}
.shelf{min-height:0;height:180px;gap:5px;border-bottom-width:10px}
.book{width:40px;font-size:.82rem;max-height:170px;border-width:1px;box-shadow:0 0 8px rgba(147,207,164,.3)}
.book:nth-child(1){height:115px!important}.book:nth-child(2){height:160px!important}.book:nth-child(3){height:140px!important}.book:nth-child(4){height:170px!important}.book:nth-child(5){height:150px!important}.book:nth-child(6){height:105px!important}
.features,.courses-section{padding:34px 0}
.section-title{font-size:1.3rem;margin-bottom:14px}.section-subtitle{display:none}
.features-grid{grid-template-columns:repeat(4,1fr);gap:12px}
.feature-card{flex-direction:column;gap:6px;padding:14px;border:1px solid var(--wood);border-radius:10px;background:var(--moss)}
.feature-card .icon{font-size:1.15rem}.feature-card h3{font-size:.95rem}.feature-card p{font-size:.8rem;line-height:1.7}
.courses-grid{grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px}
.course-card{border-right-width:3px}.card-image{display:none}.card-body{padding:14px}.card-title{font-size:1rem}.card-description{margin:2px 0 10px}
.empty-state{padding:16px}
.cta-banner{padding:30px 0}.cta-banner h2{font-size:1.25rem}.cta-banner p{margin-bottom:14px}
.main-footer{padding:24px 0 14px;font-size:.85rem}.footer-links,.footer-social{margin:10px 0;gap:16px}.enamad-container img{max-width:80px}
@media(max-width:768px){.features-grid{grid-template-columns:1fr 1fr}.hero .container{grid-template-columns:1fr}.hero{padding-top:24px;text-align:center}.hero-buttons{justify-content:center}.hero p{margin-inline:auto}}

/* product slider */
.marquee{overflow:hidden;direction:ltr;padding:14px 0}
.marquee .track{display:flex;width:max-content;animation:slide 24s linear infinite}
.marquee:hover .track,.marquee:active .track,.marquee:focus-within .track{animation-play-state:paused}
.marquee .course-card{direction:rtl;width:240px;flex:none;margin-right:16px;border:1px solid var(--neon);background:linear-gradient(160deg,var(--bark),var(--moss));box-shadow:0 0 12px rgba(147,207,164,.35)}
.marquee .card-price{font-size:1.1rem}.marquee .card-btn{background:var(--neon);color:var(--forest);font-weight:800}
@keyframes slide{to{transform:translateX(-50%)}}
@media(prefers-reduced-motion:reduce){.marquee{overflow-x:auto}.marquee .track{animation:none}}

/* calm finish */
.navbar-brand{text-shadow:none;color:var(--paper)}
.hero{background:radial-gradient(ellipse 60% 75% at 22% 65%,rgba(220,178,124,.2),transparent 70%),var(--forest)}
.book{border:0;border-top:3px solid var(--neon);background:linear-gradient(90deg,#1f3328,#2c4636 45%,#1f3328);box-shadow:none}
.book.wood{border-top-color:var(--lamp);background:linear-gradient(90deg,#33261b,#4a3827 45%,#33261b);box-shadow:none}
.marquee .course-card{border:1px solid var(--wood);border-top:2px solid var(--lamp);box-shadow:0 8px 20px rgba(0,0,0,.25)}
.marquee .course-card:hover{border-color:var(--neon)}
.feature-card .icon{color:var(--lamp);text-shadow:none}
</style>
    <!-- ====== تغییرات اعمال شده در نسخه جدید ====== -->
    <!-- 1. بهبود ریسپانسیو کارت‌ها در موبایل (یک ستون با حداکثر عرض) -->
    <!-- 2. استفاده از clamp برای تایپوگرافی و فاصله‌ها -->
    <!-- 3. اضافه کردن container با padding مناسب -->
    <!-- 4. اصلاح نوار ناوبری موبایل -->
    <!-- 5. بهبود دکمه‌ها و فرم‌ها -->
    <!-- 6. حذف عرض ۱۰۰٪ اضافی از کارت‌ها -->
    <!-- 7. اضافه کردن سایه و border-radius مدرن -->
    <!-- 8. بهبود دسترسی و کنتراست رنگ‌ها -->
    <!-- 9. اضافه کردن این کامنت برای تشخیص بارگذاری فایل جدید -->
    <!-- VERSION: 2.1 - 2026-08-06 -->
</head>
<body>
    <!-- ============================================================ -->
    <!-- HEADER -->
    <!-- ============================================================ -->
    <header class="main-header">
        <nav class="navbar">
            <div class="navbar-container">
                <a href="<?php echo url('/'); ?>" class="navbar-brand">
                    <i class="fas fa-graduation-cap"></i>
                    <span>SWMC</span>
                </a>

                <ul class="navbar-nav">
                    <li><a href="<?php echo url('/'); ?>" class="nav-link active">خانه</a></li>
                    <li><a href="<?php echo url('/webinars'); ?>" class="nav-link">وبینارها</a></li>
                    <li><a href="<?php echo url('/products'); ?>" class="nav-link">محصولات</a></li>
                    <li><a href="<?php echo url('/bots'); ?>" class="nav-link">ربات‌ها</a></li>
                    <li><a href="<?php echo url('/study/timer'); ?>" class="nav-link">ابزار مطالعه</a></li>
                </ul>

                <div class="navbar-actions">
                    <?php if ($isLoggedIn): ?>
                        <a href="<?php echo $dashboardLink; ?>" class="btn btn-outline-light btn-sm">
                            <i class="fas fa-user"></i> داشبورد
                        </a>
                        <a href="<?php echo url('/logout'); ?>" class="btn btn-danger btn-sm">
                            <i class="fas fa-sign-out-alt"></i> خروج
                        </a>
                    <?php else: ?>
                        <a href="<?php echo url('/login'); ?>" class="btn btn-outline-light btn-sm">
                            <i class="fas fa-sign-in-alt"></i> ورود
                        </a>
                        <a href="<?php echo url('/register'); ?>" class="btn btn-primary btn-sm">
                            <i class="fas fa-user-plus"></i> ثبت‌نام
                        </a>
                    <?php endif; ?>
                </div>

                <button class="navbar-toggler" id="mobileMenuToggle" aria-label="Toggle navigation">
                    <span class="toggler-icon"></span>
                    <span class="toggler-icon"></span>
                    <span class="toggler-icon"></span>
                </button>
            </div>
        </nav>

        <div class="mobile-menu" id="mobileMenu">
            <ul class="mobile-nav">
                <li><a href="<?php echo url('/'); ?>" class="mobile-nav-link">خانه</a></li>
                <li><a href="<?php echo url('/webinars'); ?>" class="mobile-nav-link">وبینارها</a></li>
                <li><a href="<?php echo url('/products'); ?>" class="mobile-nav-link">محصولات</a></li>
                <li><a href="<?php echo url('/bots'); ?>" class="mobile-nav-link">ربات‌ها</a></li>
                <?php if ($isLoggedIn): ?>
                    <li><a href="<?php echo $dashboardLink; ?>" class="mobile-nav-link">داشبورد</a></li>
                    <li><a href="<?php echo url('/logout'); ?>" class="mobile-nav-link text-danger">خروج</a></li>
                <?php else: ?>
                    <li><a href="<?php echo url('/login'); ?>" class="mobile-nav-link">ورود</a></li>
                    <li><a href="<?php echo url('/register'); ?>" class="mobile-nav-link">ثبت‌نام</a></li>
                <?php endif; ?>
            </ul>
        </div>
    </header>

    <!-- ============================================================ -->
    <!-- HERO -->
    <!-- ============================================================ -->
    <section class="hero">
        <div class="container">
            <div class="hero-content">
                <h1>چراغ مطالعه‌ات روشن است</h1>
                <p>وبینار زنده، جزوه و فلش‌کارت در SWMC. یک گوشه‌ی دنج برای درس خواندن، مثل کلبه‌ای وسط جنگل.</p>
                <div class="hero-buttons">
                    <?php if ($isLoggedIn): ?>
                        <a href="<?php echo $dashboardLink; ?>" class="btn btn-primary btn-lg">
                            <i class="fas fa-arrow-left"></i> ورود به داشبورد
                        </a>
                    <?php else: ?>
                        <a href="<?php echo url('/register'); ?>" class="btn btn-primary btn-lg">
                            <i class="fas fa-rocket"></i> شروع کنید
                        </a>
                        <a href="<?php echo url('/products'); ?>" class="btn btn-outline-light btn-lg">
                            <i class="fas fa-box"></i> مشاهده محصولات
                        </a>
                    <?php endif; ?>
                </div>
            </div>
            <div class="shelf"><span class="book wood" style="height:170px" aria-hidden="true"></span><a class="book " style="height:230px" href="<?php echo url('/webinars'); ?>">وبینارها</a><a class="book wood" style="height:195px" href="<?php echo url('/products'); ?>">فلش‌کارت</a><a class="book " style="height:250px" href="<?php echo url('/products'); ?>">جزوه‌ها</a><a class="book wood" style="height:215px" href="<?php echo url('/products'); ?>">گروه مطالعاتی</a><span class="book " style="height:150px" aria-hidden="true"></span></div>
        </div>
    </section>

    <!-- ============================================================ -->
    <!-- STATS BANNER -->
    <!-- ============================================================ -->
    <?php if ($totalWebinars || $totalStudents || $totalTeachers): ?>
    <section class="stats-banner">
        <div class="container">
            <div class="stats-grid">
                <div class="stat-item">
                    <div class="stat-number"><?php echo number_format($totalWebinars); ?></div>
                    <div class="stat-label">وبینار برگزار شده</div>
                </div>
                <div class="stat-item">
                    <div class="stat-number"><?php echo number_format($totalStudents); ?></div>
                    <div class="stat-label">دانشجو فعال</div>
                </div>
                <div class="stat-item">
                    <div class="stat-number"><?php echo number_format($totalTeachers); ?></div>
                    <div class="stat-label">مدرس حرفه‌ای</div>
                </div>
                <?php if ($satisfactionRate): ?><div class="stat-item">
                    <div class="stat-number"><?php echo $satisfactionRate; ?>%</div>
                    <div class="stat-label">رضایت کاربران</div>
                </div><?php endif; ?>
            </div>
        </div>
    </section>
    <?php endif; ?>

    <!-- ============================================================ -->
    <!-- FEATURES -->
    <!-- ============================================================ -->
    <section class="features">
        <div class="container">
            <h2 class="section-title">چرا SWMC؟</h2>
            <p class="section-subtitle">پلتفرمی جامع برای یادگیری، با امکاناتی که شما را در مسیر موفقیت همراهی می‌کند.</p>
            <div class="features-grid">
                <div class="feature-card">
                    <div class="icon"><i class="fas fa-video"></i></div><div><h3>وبینارهای زنده</h3>
                    <p>شرکت در وبینارهای زنده با اساتید مجرب و پرسش و پاسخ مستقیم</p></div>
                </div>
                <div class="feature-card">
                    <div class="icon"><i class="fas fa-book"></i></div><div><h3>محصولات دیجیتال</h3>
                    <p>دسترسی به کتاب‌ها، دوره‌ها و جزوات متنوع در هر زمان</p></div>
                </div>
                <div class="feature-card">
                    <div class="icon"><i class="fas fa-certificate"></i></div><div><h3>گواهینامه معتبر</h3>
                    <p>دریافت گواهینامه پس از اتمام دوره برای رزومه شما</p></div>
                </div>
                <div class="feature-card">
                    <div class="icon"><i class="fas fa-headset"></i></div><div><h3>پشتیبانی ۲۴/۷</h3>
                    <p>تیم پشتیبانی همیشه در دسترس است تا به سوالات شما پاسخ دهد</p></div>
                </div>
            </div>
        </div>
    </section>

    <!-- ============================================================ -->
    <!-- WEBINARS SECTION (برترین وبینارها) -->
    <!-- ============================================================ -->
    <section class="courses-section">
        <div class="container">
            <h2 class="section-title">وبینارهای برتر</h2>
            <p class="section-subtitle">جدیدترین وبینارهای برگزار شده توسط اساتید برتر</p>
            <?php if (!empty($featuredWebinars)): ?>
                <div class="courses-grid">
                    <?php foreach ($featuredWebinars as $webinar): ?>
                        <div class="course-card">
                            <div class="card-image"><i class="fas fa-video"></i></div>
                            <div class="card-body">
                                <div class="card-title">
                                    <a href="<?php echo url('/webinar/' . $webinar['id']); ?>">
                                        <?php echo htmlspecialchars($webinar['title']); ?>
                                    </a>
                                </div>
                                <div class="card-meta">
                                    <i class="fas fa-user"></i> <?php echo htmlspecialchars($webinar['teacher_name'] ?? 'مدرس'); ?>
                                    <?php if (!empty($webinar['duration'])): ?>
                                        <span style="margin-right:12px;"><i class="fas fa-clock"></i> <?php echo (int)$webinar['duration']; ?> دقیقه</span>
                                    <?php endif; ?>
                                </div>
                                <div class="card-description">
                                    <?php echo htmlspecialchars(mb_substr($webinar['description'] ?? '', 0, 80)) . (mb_strlen($webinar['description'] ?? '') > 80 ? '...' : ''); ?>
                                </div>
                                <div class="card-footer">
                                    <div class="card-price">
                                        <?php if (!empty($webinar['discount_price']) && $webinar['discount_price'] < $webinar['price']): ?>
                                            <span class="original"><?php echo number_format($webinar['price'] / 10); ?></span>
                                            <?php echo number_format($webinar['discount_price'] / 10); ?> تومان
                                        <?php else: ?>
                                            <?php echo number_format($webinar['price'] / 10); ?> تومان
                                        <?php endif; ?>
                                    </div>
                                    <a href="<?php echo url('/webinar/' . $webinar['id']); ?>" class="card-btn">مشاهده</a>
                                </div>
                            </div>
                        </div>
                    <?php endforeach; ?>
                </div>
            <?php else: ?>
                <div class="empty-state">
                    <div class="icon">📺</div>
                    <p>هیچ وبیناری برای نمایش وجود ندارد</p>
                    <small style="color:#94a3b8;">به زودی وبینارهای جدید اضافه می‌شوند</small>
                </div>
            <?php endif; ?>
        </div>
    </section>

    <!-- ============================================================ -->
    <!-- PRODUCTS SECTION (برترین محصولات) -->
    <!-- ============================================================ -->
    <section class="courses-section alt">
        <div class="container">
            <h2 class="section-title">محصولات برتر</h2>
            <p class="section-subtitle">مجموعه‌ای از محصولات دیجیتال برای ارتقای مهارت‌های شما</p>
            <?php if (!empty($featuredProducts)): ?>
                <div class="courses-grid">
                    <?php foreach ($featuredProducts as $product): ?>
                        <div class="course-card">
                            <div class="card-image"><i class="fas fa-file-alt"></i></div>
                            <div class="card-body">
                                <div class="card-title">
                                    <a href="<?php echo url('/product/' . $product['id']); ?>">
                                        <?php echo htmlspecialchars($product['name']); ?>
                                    </a>
                                </div>
                                <div class="card-meta">
                                    <i class="fas fa-user"></i> <?php echo htmlspecialchars($product['teacher_name'] ?? 'مدرس'); ?>
                                    <?php if (!empty($product['file_size'])): ?>
                                        <span style="margin-right:12px;"><i class="fas fa-file"></i> <?php echo round($product['file_size'] / 1024 / 1024, 2); ?> MB</span>
                                    <?php endif; ?>
                                </div>
                                <div class="card-description">
                                    <?php echo htmlspecialchars(mb_substr($product['description'] ?? '', 0, 80)) . (mb_strlen($product['description'] ?? '') > 80 ? '...' : ''); ?>
                                </div>
                                <div class="card-footer">
                                    <div class="card-price">
                                        <?php if (!empty($product['discount_price']) && $product['discount_price'] < $product['price']): ?>
                                            <span class="original"><?php echo number_format($product['price'] / 10); ?></span>
                                            <?php echo number_format($product['discount_price'] / 10); ?> تومان
                                        <?php else: ?>
                                            <?php echo number_format($product['price'] / 10); ?> تومان
                                        <?php endif; ?>
                                    </div>
                                    <a href="<?php echo url('/product/' . $product['id']); ?>" class="card-btn">مشاهده</a>
                                </div>
                            </div>
                        </div>
                    <?php endforeach; ?>
                </div>
            <?php else: ?>
                <div class="empty-state">
                    <div class="icon">📦</div>
                    <p>هیچ محصولی برای نمایش وجود ندارد</p>
                    <small style="color:#94a3b8;">به زودی محصولات جدید اضافه می‌شوند</small>
                </div>
            <?php endif; ?>
        </div>
    </section>

    <!-- ============================================================ -->
    <!-- CTA BANNER -->
    <!-- ============================================================ -->
    <section class="cta-banner">
        <div class="container">
            <h2>آماده شروع یادگیری هستید؟</h2>
            <p>همین حالا ثبت‌نام کنید و به جمع دانشجویان ما بپیوندید.</p>
            <a href="<?php echo url('/register'); ?>" class="btn">
                <i class="fas fa-rocket"></i> شروع کنید
            </a>
        </div>
    </section>

    <!-- ============================================================ -->
    <!-- FOOTER -->
    <!-- ============================================================ -->
    <footer class="main-footer">
        <div class="container">
            <div class="footer-content">
                <div class="footer-brand">
                    <h3><i class="fas fa-graduation-cap"></i> SWMC</h3>
                    <p>پلتفرم آموزش آنلاین با بهترین اساتید</p>
                </div>
                <div class="footer-links">
                    <a href="<?php echo url('/about'); ?>">درباره ما</a>
                    <a href="<?php echo url('/contact'); ?>">تماس با ما</a>
                    <a href="<?php echo url('/privacy'); ?>">حریم خصوصی</a>
                    <a href="<?php echo url('/terms'); ?>">شرایط استفاده</a>
                </div>
                <div class="footer-social">
                    <a href="#" aria-label="Telegram"><i class="fab fa-telegram"></i></a>
                    <a href="#" aria-label="Instagram"><i class="fab fa-instagram"></i></a>
                    <a href="#" aria-label="YouTube"><i class="fab fa-youtube"></i></a>
                </div>
            </div>

            <div class="enamad-container">
                <a referrerpolicy="origin" target="_blank" href="https://trustseal.enamad.ir/?id=762718&Code=4jPZ5IqOevlyYSZPDePiqgPNFuBzxszQ">
                    <img referrerpolicy="origin" src="https://trustseal.enamad.ir/logo.aspx?id=762718&Code=4jPZ5IqOevlyYSZPDePiqgPNFuBzxszQ" alt="نماد اعتماد الکترونیکی" code="4jPZ5IqOevlyYSZPDePiqgPNFuBzxszQ" style="max-width:100%; height:auto; cursor:pointer;">
                </a>
            </div>

            <div class="footer-bottom">
                <p>&copy; <?php echo date('Y'); ?> مطالعه با آقای سازنده. تمامی حقوق محفوظ است.</p>
            </div>
        </div>
    </footer>

    <script>
        // Mobile menu toggle
        document.addEventListener('DOMContentLoaded', function() {
            const toggle = document.getElementById('mobileMenuToggle');
            const menu = document.getElementById('mobileMenu');
            if (toggle && menu) {
                toggle.addEventListener('click', function() {
                    menu.classList.toggle('open');
                    toggle.classList.toggle('active');
                });
            }
        });
    </script>
<script>
(function(){
  var g=document.querySelector('.courses-section.alt .courses-grid');
  if(!g||!g.children.length)return;
  var items=[].slice.call(g.children),half=items.slice(),w=items.length*256;
  function copy(n){var c=n.cloneNode(true);c.setAttribute('aria-hidden','true');c.querySelectorAll('a').forEach(function(a){a.tabIndex=-1});return c}
  while(w<1100){items.forEach(function(n){half.push(copy(n))});w+=items.length*256}
  var t=document.createElement('div');t.className='track';
  half.forEach(function(n){t.appendChild(n)});
  half.forEach(function(n){t.appendChild(copy(n))});
  t.style.animationDuration=(half.length*5)+'s';
  g.className='marquee';g.appendChild(t);
})();
</script>
<?php echo BotPayController::banner(); ?>
</body>
</html>