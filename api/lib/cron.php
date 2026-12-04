<?php
// Cron на Beget каждые 5 минут: отправка писем из очереди и удаление записей старше срока хранения.
// Пишет строку в вывод только когда что-то произошло; в crontab вывод дописывается в ~/refaced-data/cron.log.

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}

define('REFACED_API', true);
require __DIR__ . '/bootstrap.php';

try {
    $log = data_dir() . '/cron.log';
    if (is_file($log) && filesize($log) > 512 * 1024) {
        rename($log, $log . '.1');
    }
    $mail = flush_mail_queue(20);
    $removed = cleanup();
    if ($mail['sent'] || $mail['failed'] || $removed) {
        printf("%s sent=%d failed=%d removed=%d%s\n", date('Y-m-d H:i:s'), $mail['sent'], $mail['failed'], $removed, $mail['error'] !== '' ? ' error=' . $mail['error'] : '');
    }
} catch (Throwable $e) {
    printf("%s error=%s\n", date('Y-m-d H:i:s'), $e->getMessage());
    exit(1);
}
