<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="csrf-token" content="<?php echo Session::getCsrfToken(); ?>">
    <title><?php echo e($pageTitle ?? 'SWMC | Study With Mr Creator'); ?></title>
    <!-- Font Awesome -->
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
    <!-- Google Fonts (Vazirmatn) -->
    <link href="https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css" rel="stylesheet">
    <link rel="stylesheet" href="<?php echo asset('css/style.css'); ?>">
    <?php if (isset($extraStyles)): ?>
        <?php echo $extraStyles; ?>
    <?php endif; ?>
    <style>
        /* ============================================================
           بهبود دکمه خروج در نوار ناوبری و منوی موبایل
           ============================================================ */
        .btn-logout {
            background: #fee2e2 !important;
            color: #dc2626 !important;
            border: 1px solid #fecaca !important;
            transition: all 0.2s ease;
        }
        .btn-logout:hover {
            background: #fecaca !important;
            border-color: #f87171 !important;
            transform: translateY(-2px);
        }
        .btn-logout i {
            margin-left: 6px;
        }

        .mobile-nav-link.text-danger {
            color: #dc2626 !important;
            font-weight: 600;
        }
        .mobile-nav-link.text-danger:hover {
            background: #fee2e2 !important;
        }

        /* بهبود نمایش در موبایل */
        @media (max-width: 768px) {
            .navbar-actions .btn-logout span {
                display: none;
            }
            .navbar-actions .btn-logout i {
                margin-left: 0;
            }
        }

        /* ============================================================
           استایل منوی همبرگری (سه خط افقی)
           ============================================================ */
        .navbar-toggler {
            display: none;
            flex-direction: column;
            gap: 4px;
            background: none;
            border: none;
            cursor: pointer;
            padding: 8px 4px;
            z-index: 1001;
        }
        .navbar-toggler .toggler-icon {
            width: 28px;
            height: 3px;
            background: #1e293b;
            border-radius: 4px;
            transition: all 0.25s ease;
            display: block;
        }
        .navbar-toggler.active .toggler-icon:nth-child(1) {
            transform: rotate(45deg) translate(5px, 5px);
        }
        .navbar-toggler.active .toggler-icon:nth-child(2) {
            opacity: 0;
        }
        .navbar-toggler.active .toggler-icon:nth-child(3) {
            transform: rotate(-45deg) translate(5px, -5px);
        }

        /* منوی موبایل */
        .mobile-menu {
            display: none;
            background: #ffffff;
            padding: 16px 24px;
            border-top: 1px solid #f1f5f9;
            box-shadow: 0 4px 20px rgba(0,0,0,0.05);
        }
        .mobile-menu.open {
            display: block;
        }

        .mobile-nav {
            list-style: none;
            display: flex;
            flex-direction: column;
            gap: 8px;
            padding: 0;
            margin: 0;
        }
        .mobile-nav .mobile-nav-link {
            padding: 10px 16px;
            border-radius: 12px;
            font-weight: 500;
            color: #1e293b;
            transition: background 0.2s;
            text-decoration: none;
            display: block;
        }
        .mobile-nav .mobile-nav-link:hover {
            background: #f1f5f9;
        }
        .mobile-nav .mobile-nav-link.text-danger {
            color: #dc2626 !important;
        }
        .mobile-nav .mobile-nav-link.text-danger:hover {
            background: #fee2e2 !important;
        }

        @media (max-width: 768px) {
            .navbar-toggler {
                display: flex !important;
            }
        }
        @media (min-width: 769px) {
            .mobile-menu {
                display: none !important;
            }
        }
    </style>
</head>
<body>
    <!-- ============================================================ -->
    <!-- MODERN NAVBAR -->
    <!-- ============================================================ -->
    <header class="main-header">
        <nav class="navbar">
            <div class="navbar-container">
                <a href="<?php echo url('/'); ?>" class="navbar-brand">
                    <i class="fas fa-graduation-cap"></i>
                    <span>SWMC</span>
                </a>

                <ul class="navbar-nav">
                    <li><a href="<?php echo url('/'); ?>" class="nav-link <?php echo ($_SERVER['REQUEST_URI'] == '/' || $_SERVER['REQUEST_URI'] == '/home') ? 'active' : ''; ?>">خانه</a></li>
                    <li><a href="<?php echo url('/webinars'); ?>" class="nav-link <?php echo strpos($_SERVER['REQUEST_URI'], '/webinars') !== false ? 'active' : ''; ?>">وبینارها</a></li>
                    <li><a href="<?php echo url('/products'); ?>" class="nav-link <?php echo strpos($_SERVER['REQUEST_URI'], '/products') !== false ? 'active' : ''; ?>">محصولات</a></li>
                    <li><a href="<?php echo url('/bots'); ?>" class="nav-link">ربات‌ها</a></li>
                </ul>

                <div class="navbar-actions">
                    <?php if (Session::isAuthenticated()): ?>
                        <?php 
                            $role = Session::get('role');
                            $dashboardLink = $role === 'admin' ? url('/admin/dashboard') : ($role === 'teacher' ? url('/teacher/dashboard') : url('/user/dashboard'));
                        ?>
                        <a href="<?php echo $dashboardLink; ?>" class="btn btn-outline-light btn-sm">
                            <i class="fas fa-user"></i> <span>داشبورد</span>
                        </a>
                        <a href="<?php echo url('/logout'); ?>" class="btn btn-logout btn-sm">
                            <i class="fas fa-sign-out-alt"></i> <span>خروج</span>
                        </a>
                    <?php else: ?>
                        <a href="<?php echo url('/login'); ?>" class="btn btn-outline-light btn-sm">
                            <i class="fas fa-sign-in-alt"></i> <span>ورود</span>
                        </a>
                        <a href="<?php echo url('/register'); ?>" class="btn btn-primary btn-sm">
                            <i class="fas fa-user-plus"></i> <span>ثبت‌نام</span>
                        </a>
                    <?php endif; ?>
                </div>

                <!-- دکمه سه خط (همبرگر) -->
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
                <?php if (Session::isAuthenticated()): ?>
                    <li><a href="<?php echo $dashboardLink ?? url('/dashboard'); ?>" class="mobile-nav-link">داشبورد</a></li>
                    <li><a href="<?php echo url('/logout'); ?>" class="mobile-nav-link text-danger"><i class="fas fa-sign-out-alt"></i> خروج</a></li>
                <?php else: ?>
                    <li><a href="<?php echo url('/login'); ?>" class="mobile-nav-link">ورود</a></li>
                    <li><a href="<?php echo url('/register'); ?>" class="mobile-nav-link">ثبت‌نام</a></li>
                <?php endif; ?>
            </ul>
        </div>
    </header>

    <!-- ============================================================ -->
    <!-- MAIN CONTENT -->
    <!-- ============================================================ -->
    <main>
        <?php if ($flash = flash('success')): ?>
            <div class="alert alert-success alert-dismissible fade show" role="alert">
                <?php echo e($flash); ?>
                <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
            </div>
        <?php endif; ?>
        <?php if ($flash = flash('error')): ?>
            <div class="alert alert-danger alert-dismissible fade show" role="alert">
                <?php echo e($flash); ?>
                <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
            </div>
        <?php endif; ?>
        <?php if ($flash = flash('warning')): ?>
            <div class="alert alert-warning alert-dismissible fade show" role="alert">
                <?php echo e($flash); ?>
                <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
            </div>
        <?php endif; ?>

        <?php echo $content; ?>
    </main>

    <!-- ============================================================ -->
    <!-- FOOTER با اینماد -->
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

            <!-- لوگوی اینماد -->
            <div class="enamad-container" style="text-align:center; margin:12px 0 0; padding:8px 0;">
                <a referrerpolicy="origin" target="_blank" href="https://trustseal.enamad.ir/?id=762718&Code=4jPZ5IqOevlyYSZPDePiqgPNFuBzxszQ">
                    <img referrerpolicy="origin" src="https://trustseal.enamad.ir/logo.aspx?id=762718&Code=4jPZ5IqOevlyYSZPDePiqgPNFuBzxszQ" alt="نماد اعتماد الکترونیکی" code="4jPZ5IqOevlyYSZPDePiqgPNFuBzxszQ" style="max-width:100%; height:auto; cursor:pointer;">
                </a>
            </div>

            <div class="footer-bottom">
                <p>&copy; <?php echo date('Y'); ?> مطالعه با آقای سازنده. تمامی حقوق محفوظ است.</p>
            </div>
        </div>
    </footer>

    <script src="<?php echo asset('js/app.js'); ?>"></script>
    <?php if (isset($extraScripts)): ?>
        <?php echo $extraScripts; ?>
    <?php endif; ?>
    <script>
        document.addEventListener('DOMContentLoaded', function() {
            // ============================================================
            // منوی همبرگر (سه خط افقی)
            // ============================================================
            const toggle = document.getElementById('mobileMenuToggle');
            const menu = document.getElementById('mobileMenu');
            
            if (toggle && menu) {
                toggle.addEventListener('click', function(e) {
                    e.stopPropagation();
                    menu.classList.toggle('open');
                    toggle.classList.toggle('active');
                });

                // بستن منو با کلیک روی لینک‌ها
                menu.querySelectorAll('.mobile-nav-link').forEach(function(link) {
                    link.addEventListener('click', function() {
                        menu.classList.remove('open');
                        toggle.classList.remove('active');
                    });
                });

                // بستن منو با کلیک بیرون
                document.addEventListener('click', function(e) {
                    if (!menu.contains(e.target) && !toggle.contains(e.target)) {
                        menu.classList.remove('open');
                        toggle.classList.remove('active');
                    }
                });
            }

            // ============================================================
            // هایلایت کردن لینک فعال
            // ============================================================
            const currentPath = window.location.pathname;
            document.querySelectorAll('.navbar-nav .nav-link, .mobile-nav .mobile-nav-link').forEach(function(link) {
                const href = link.getAttribute('href');
                if (href && href !== '/' && currentPath.indexOf(href) !== -1) {
                    link.classList.add('active');
                }
                if (href === '/' && (currentPath === '/' || currentPath === '')) {
                    link.classList.add('active');
                }
            });
        });
    </script>
<?php echo BotPayController::banner(); ?>
</body>
</html>