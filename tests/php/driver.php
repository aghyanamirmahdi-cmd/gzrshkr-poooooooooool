<?php
// فقط برای تست: هر خط ورودی یک دستور JSON است
declare(strict_types=1);
require __DIR__ . '/shim.php';

$db = Database::getInstance()->getConnection();
while (($line = fgets(STDIN)) !== false) {
    $c = json_decode($line, true);
    try {
        $now = $c['now'] ?? null;
        $engine = new ExamEngine($db, $now === null ? null : static fn (): int => $now);
        $out = match ($c['cmd']) {
            'sync' => ExamSyncApi::process('POST', $c['raw'], $c['time'], $c['nonce'], $c['sign']),
            'engine' => $engine->{$c['method']}(...$c['args']),
            'api' => ExamApi::process($db, $c['req']),
            'sql' => (static function () use ($db, $c) {
                $st = $db->prepare($c['sql']);
                $st->execute($c['params']);
                return $st->columnCount() ? $st->fetchAll(PDO::FETCH_ASSOC) : (int) $db->lastInsertId();
            })(),
            'percents' => array_map(static fn ($a) => ExamEngine::percent(...$a), $c['cases']),
        };
        $reply = ['ok' => $out];
    } catch (ExamError $e) {
        $reply = ['error' => $e->errorCode];
    } catch (Throwable $e) {
        $reply = ['fatal' => get_class($e) . ': ' . $e->getMessage() . ' @' . $e->getLine()];
    }
    echo json_encode($reply, JSON_UNESCAPED_UNICODE), "\n";
}
