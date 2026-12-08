<?php
// Служебные команды по SSH:
//   php admin.php status         — очередь писем и готовность почты
//   php admin.php list           — записи с сегодняшнего дня
//   php admin.php delete ID      — удалить запись (освобождает время, письмо по ней не уйдёт)
//   php admin.php send-test      — тестовое письмо на mail_to (без данных клиентов)
//   php admin.php export С ПО    — записи с датой визита С…ПО (ГГГГ-ММ-ДД) в CSV для ежемесячной сверки с продажами;
//                                  только в stdout, на сервере файл не создаётся. Телефон — цифрами, 7XXXXXXXXXX.
//                                  Формат для русского Excel: разделитель «;», UTF-8 с BOM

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
    $stmt = $db->prepare('SELECT id, boutique, date, time, name, phone, marketing_consent, mail_status, created_at, sku_title FROM bookings WHERE date >= ? ORDER BY date, time');
    $stmt->execute([today()->format('Y-m-d')]);
    foreach ($stmt->fetchAll() as $row) {
        printf("#%d %s %s %s | %s | %s | рассылка: %s | письмо: %s | создана %s%s\n", $row['id'], $row['boutique'], $row['date'], $row['time'], $row['name'], $row['phone'], $row['marketing_consent'] ? 'да' : 'нет', $row['mail_status'], $row['created_at'], $row['sku_title'] ? " | примерка: {$row['sku_title']}" : '');
    }
} elseif ($command === 'export' && preg_match('/^\d{4}-\d{2}-\d{2}$/', $argv[2] ?? '') && preg_match('/^\d{4}-\d{2}-\d{2}$/', $argv[3] ?? '')) {
    $columns = ['id', 'boutique', 'date', 'time', 'phone', 'sku', 'sku_title AS title', 'utm_source', 'utm_medium', 'utm_campaign', 'referrer_host', 'landing_path', 'created_at', 'marketing_consent'];
    $stmt = $db->prepare('SELECT ' . implode(', ', $columns) . ' FROM bookings WHERE date BETWEEN ? AND ? ORDER BY date, time');
    $stmt->execute([$argv[2], $argv[3]]);
    $out = fopen('php://stdout', 'w');
    fwrite($out, "\xEF\xBB\xBF");
    fputcsv($out, array_map(static fn($column) => preg_replace('/^.* AS /', '', $column), $columns), ';', '"', '');
    foreach ($stmt->fetchAll() as $row) {
        $digits = preg_replace('/\D/', '', $row['phone']);
        if (strlen($digits) === 10) {
            $digits = '7' . $digits;
        } elseif (strlen($digits) === 11 && $digits[0] === '8') {
            $digits = '7' . substr($digits, 1);
        }
        $row['phone'] = $digits;
        // Ячейка, начинающаяся с = + - @, в Excel станет формулой.
        $row = array_map(static fn($value) => is_string($value) && preg_match('/^[=+\-@]/', $value) ? "'" . $value : $value, $row);
        fputcsv($out, array_values($row), ';', '"', '');
    }
    fclose($out);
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
    fwrite(STDERR, "команды: status | list | delete ID | send-test | export ГГГГ-ММ-ДД ГГГГ-ММ-ДД\n");
    exit(1);
}
