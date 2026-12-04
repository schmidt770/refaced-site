<?php
// Служебные команды по SSH:
//   php admin.php status         — очередь писем и готовность почты
//   php admin.php list           — записи с сегодняшнего дня
//   php admin.php delete ID      — удалить запись (освобождает время, письмо по ней не уйдёт)
//   php admin.php send-test      — тестовое письмо на mail_to (без данных клиентов)

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}

define('REFACED_API', true);
require __DIR__ . '/bootstrap.php';

$command = $argv[1] ?? 'status';
$db = db();

if ($command === 'status') {
    $config = config();
    echo 'data: ' . data_dir() . "\n";
    echo 'mail: ' . (mail_ready($config) ? 'настроена (' . $config['mail_from'] . ' → ' . $config['mail_to'] . ')' : 'не настроена — письма ждут в очереди') . "\n";
    foreach ($db->query('SELECT mail_status, COUNT(*) AS n FROM bookings GROUP BY mail_status') as $row) {
        echo "  {$row['mail_status']}: {$row['n']}\n";
    }
    $error = $db->query("SELECT mail_error FROM bookings WHERE mail_error IS NOT NULL ORDER BY id DESC LIMIT 1")->fetchColumn();
    if ($error) {
        echo "last error: {$error}\n";
    }
} elseif ($command === 'list') {
    $stmt = $db->prepare('SELECT id, boutique, date, time, name, phone, marketing_consent, mail_status, created_at FROM bookings WHERE date >= ? ORDER BY date, time');
    $stmt->execute([today()->format('Y-m-d')]);
    foreach ($stmt->fetchAll() as $row) {
        printf("#%d %s %s %s | %s | %s | рассылка: %s | письмо: %s | создана %s\n", $row['id'], $row['boutique'], $row['date'], $row['time'], $row['name'], $row['phone'], $row['marketing_consent'] ? 'да' : 'нет', $row['mail_status'], $row['created_at']);
    }
} elseif ($command === 'delete' && ctype_digit($argv[2] ?? '')) {
    $stmt = $db->prepare('DELETE FROM bookings WHERE id = ?');
    $stmt->execute([(int) $argv[2]]);
    echo $stmt->rowCount() ? "удалена #{$argv[2]}\n" : "нет записи #{$argv[2]}\n";
} elseif ($command === 'send-test') {
    $config = config();
    if (!mail_ready($config)) {
        fwrite(STDERR, "почта не настроена: заполните mail_from и smtp_password в " . data_dir() . "/config.php\n");
        exit(1);
    }
    smtp_send($config, 'Проверка почты сайта REFACED', "Тестовое письмо: отправка уведомлений о записях с сайта refaced.ru работает.\r\n", 'test-' . time() . '@refaced.ru');
    echo "отправлено на {$config['mail_to']}\n";
} else {
    fwrite(STDERR, "команды: status | list | delete ID | send-test\n");
    exit(1);
}
