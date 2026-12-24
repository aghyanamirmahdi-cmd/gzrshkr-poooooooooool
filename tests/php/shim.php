<?php
// فقط برای تست: سایت روی SQLite اجرا می‌شود (چند دستور مخصوص MySQL ترجمه می‌شوند)
declare(strict_types=1);

define('BOT_PAY_SECRET', str_repeat('k', 40));
define('BOT_PAY_SECRET_OLD', '');
define('TELEGRAM_BOT', 'testbot');
define('BASE_URL', getenv('TEST_BASE_URL') ?: 'http://127.0.0.1');
date_default_timezone_set('Asia/Tehran');

class SqlitePdo extends PDO
{
    public static function translate(string $sql): string
    {
        if (preg_match("/^SHOW COLUMNS FROM (\w+) LIKE '(\w+)'$/", $sql, $m)) {
            return "SELECT name FROM pragma_table_info('$m[1]') WHERE name='$m[2]'";
        }
        if (str_starts_with($sql, 'CREATE TABLE')) {
            $sql = preg_replace('/\) ENGINE=.*$/s', ')', $sql);
            $sql = str_replace(['CHARACTER SET utf8mb4 COLLATE utf8mb4_bin', 'UNSIGNED'], '', $sql);
            $sql = preg_replace('/(BIG)?INT\s+AUTO_INCREMENT PRIMARY KEY/', 'INTEGER PRIMARY KEY AUTOINCREMENT', $sql);
            $sql = preg_replace('/UNIQUE KEY \w+ \(/', 'UNIQUE (', $sql);
            return preg_replace('/,\s*KEY \w+ \([^)]*\)/', '', $sql);
        }
        $sql = str_replace('INSERT IGNORE', 'INSERT OR IGNORE', $sql);
        if (str_contains($sql, 'ON DUPLICATE KEY UPDATE')) {
            $sql = str_replace('ON DUPLICATE KEY UPDATE', 'ON CONFLICT DO UPDATE SET', $sql);
            $sql = preg_replace('/VALUES\((`\w+`)\)/', 'excluded.$1', $sql);
        }
        return $sql;
    }

    public function exec(string $statement): int|false
    {
        return parent::exec(self::translate($statement));
    }

    public function prepare(string $query, array $options = []): PDOStatement|false
    {
        return parent::prepare(self::translate($query), $options);
    }

    public function query(string $query, ?int $fetchMode = null, mixed ...$args): PDOStatement|false
    {
        return parent::query(self::translate($query));
    }
}

class Database
{
    private static ?self $instance = null;
    private PDO $pdo;

    private function __construct()
    {
        $this->pdo = new SqlitePdo('sqlite:' . getenv('TEST_DB'));
        $this->pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    }

    public static function getInstance(): self
    {
        return self::$instance ??= new self();
    }

    public function getConnection(): PDO
    {
        return $this->pdo;
    }
}

$site = rtrim((string) getenv('SITE_DIR'), '/');
require "$site/ec_api.php";
require "$site/ec_engine.php";
require "$site/ec_web.php";
