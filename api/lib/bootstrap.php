<?php
// Запись на диагностику: расписание, база SQLite вне public_html, очередь писем на info@refaced.ru.

if (!defined('REFACED_API')) {
    http_response_code(404);
    exit;
}

date_default_timezone_set('Europe/Moscow');

const BOUTIQUES = [
    'moyka' => ['name' => 'REFACED Мойка', 'address' => 'наб. реки Мойки, 58'],
    'petrovsky' => ['name' => 'REFACED Петровский', 'address' => 'Петровский пр., 22, корп. 2'],
];

// Запись ежедневно; last — последнее время записи включительно. Дни — как date('w'), 0 — воскресенье.
// Тот же шаблон — в демо assets/js/booking-api.js.
const SCHEDULE = [
    'moyka' => ['days' => [0, 1, 2, 3, 4, 5, 6], 'from' => '11:00', 'last' => '20:30', 'step' => 30],
    'petrovsky' => ['days' => [0, 1, 2, 3, 4, 5, 6], 'from' => '11:00', 'last' => '20:30', 'step' => 30],
];
const DAYS_AHEAD = 14;

// Разовые выходные обоих бутиков по московскому времени.
const CLOSED_DATES = ['2026-12-31', '2027-01-01', '2027-01-02'];

// Сроки хранения — как в privacy.html: запись — год с даты визита (п. 6.3), хеш IP — сутки (п. 3.1).
const BOOKING_RETENTION = '-1 year';
const HIT_RETENTION = 86400;

const RATE_LIMIT = 6;
const RATE_WINDOW = 600;

// Повторная отправка письма, если прошлая попытка оборвалась, не дождавшись ответа сервера.
const MAIL_STALE_CLAIM = 600;

const CONSENT_VERSION = 'consent.html от 08.12.2026';
const PHONE_FALLBACK = 'Не удалось записаться. Позвоните нам: 8 (800) 500-50-43.';

// Колонки, добавленные после запуска: модель для примерки и источник перехода. Старые записи остаются с NULL.
const ADDED_COLUMNS = ['sku', 'sku_title', 'utm_source', 'utm_medium', 'utm_campaign', 'referrer_host', 'landing_path'];

const MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
const WEEKDAYS = ['воскресенье', 'понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота'];

// На Beget: ~/<сайт>/public_html/api/lib → ~/refaced-data. Для локальной проверки — переменная REFACED_DATA_DIR.
// Файлы внутри закрывает сама папка (0700). chmod файлам не делаем: на Beget PHP сайта и SSH/cron работают
// от разных пользователей с доступом через ACL папки, а chmod сбрасывает маску ACL.
function data_dir(): string
{
    static $real = null;
    if ($real !== null) {
        return $real;
    }
    $dir = rtrim(getenv('REFACED_DATA_DIR') ?: dirname(__DIR__, 4) . '/refaced-data', '/');
    if (!is_dir($dir) && !mkdir($dir, 0700, true) && !is_dir($dir)) {
        throw new RuntimeException('Нет папки данных');
    }
    $docroot = realpath(dirname(__DIR__, 2));
    $path = realpath($dir);
    if ($docroot !== false && strpos($path . '/', $docroot . '/') === 0) {
        throw new RuntimeException('Папка данных внутри public_html');
    }
    $real = $path;
    return $real;
}

function config(): array
{
    static $config = null;
    if ($config !== null) {
        return $config;
    }
    $defaults = [
        'mail_to' => 'info@refaced.ru',
        'mail_from' => '',
        'smtp_user' => '',
        'smtp_password' => '',
        'smtp_host' => 'smtp.yandex.ru',
        'smtp_port' => 465,
        'smtp_secure' => 'ssl',
    ];
    $file = data_dir() . '/config.php';
    $loaded = is_file($file) ? include $file : [];
    $config = array_merge($defaults, is_array($loaded) ? $loaded : []);
    return $config;
}

function mail_ready(array $config): bool
{
    return trim($config['mail_from']) !== '' && $config['smtp_password'] !== '' && trim($config['mail_to']) !== '';
}

function secret(): string
{
    $file = data_dir() . '/secret.key';
    if (!is_file($file)) {
        $handle = @fopen($file, 'x');
        if ($handle) {
            fwrite($handle, bin2hex(random_bytes(32)));
            fclose($handle);
        }
    }
    $secret = trim((string) file_get_contents($file));
    if (strlen($secret) < 32) {
        throw new RuntimeException('Пустой secret.key');
    }
    return $secret;
}

function db(): PDO
{
    static $pdo = null;
    if ($pdo !== null) {
        return $pdo;
    }
    $file = data_dir() . '/bookings.sqlite';
    $pdo = new PDO('sqlite:' . $file, null, null, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
    ]);
    $pdo->exec('PRAGMA busy_timeout = 5000');
    $pdo->exec("CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        boutique TEXT NOT NULL,
        date TEXT NOT NULL,
        time TEXT NOT NULL,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        marketing_consent INTEGER NOT NULL DEFAULT 0,
        consent_version TEXT NOT NULL,
        created_at TEXT NOT NULL,
        mail_status TEXT NOT NULL DEFAULT 'pending',
        mail_attempts INTEGER NOT NULL DEFAULT 0,
        mail_next_at INTEGER NOT NULL DEFAULT 0,
        mail_claimed_at INTEGER,
        mail_sent_at TEXT,
        mail_error TEXT,
        UNIQUE (boutique, date, time)
    )");
    $pdo->exec('CREATE TABLE IF NOT EXISTS hits (ip_hash TEXT NOT NULL, kind TEXT NOT NULL, at INTEGER NOT NULL)');
    $pdo->exec('CREATE INDEX IF NOT EXISTS hits_lookup ON hits (ip_hash, kind, at)');
    $existing = array_column($pdo->query('PRAGMA table_info(bookings)')->fetchAll(), 'name');
    foreach (array_diff(ADDED_COLUMNS, $existing) as $column) {
        try {
            $pdo->exec("ALTER TABLE bookings ADD COLUMN {$column} TEXT");
        } catch (PDOException $e) {
            // Параллельный запрос успел добавить колонку первым.
            if (stripos($e->getMessage(), 'duplicate column') === false) {
                throw $e;
            }
        }
    }
    return $pdo;
}

// Каталог сайта (assets/data/catalog.json): по нему проверяется модель, которую посетитель хочет примерить.
function catalog_product(string $sku): ?array
{
    static $products = null;
    if ($products === null) {
        $products = [];
        $data = json_decode((string) @file_get_contents(dirname(__DIR__, 2) . '/assets/data/catalog.json'), true);
        foreach (($data['products'] ?? []) as $product) {
            if (isset($product['sku'], $product['title'])) {
                $products[$product['sku']] = $product;
            }
        }
    }
    return $products[$sku] ?? null;
}

// Источник перехода из source.js: метки utm — латиница, цифры, «_», «.», «-», до 64 символов; сайт — только домен.
function clean_source($source): array
{
    $source = is_array($source) ? $source : [];
    $text = static fn($key) => is_string($source[$key] ?? null) ? $source[$key] : '';
    $clean = [];
    foreach (['utm_source', 'utm_medium', 'utm_campaign'] as $key) {
        $value = substr(preg_replace('/[^A-Za-z0-9_.\-]/', '', $text($key)), 0, 64);
        $clean[$key] = $value !== '' ? $value : null;
    }
    $host = strtolower($text('referrer'));
    $clean['referrer_host'] = preg_match('/^[a-z0-9.\-]{1,253}$/', $host) ? $host : null;
    $path = $text('landing');
    $clean['landing_path'] = preg_match('~^/[A-Za-z0-9_./\-]{0,99}$~', $path) ? $path : null;
    return $clean;
}

// Наличие по каталогу на момент отправки письма; модели, пропавшей из каталога, — «нет данных».
function stock_line(?array $product): string
{
    if ($product === null) {
        return 'нет данных';
    }
    $stock = is_array($product['stock'] ?? null) ? $product['stock'] : [];
    $parts = [];
    foreach (BOUTIQUES as $id => $boutique) {
        $count = (int) ($stock[$id] ?? 0);
        if ($count > 0) {
            $parts[] = str_replace('REFACED ', '', $boutique['name']) . " — {$count} шт.";
        }
    }
    return $parts ? implode(', ', $parts) : 'нет';
}

function today(): DateTimeImmutable
{
    return new DateTimeImmutable('today');
}

function last_day(): DateTimeImmutable
{
    return today()->modify('+' . (DAYS_AHEAD - 1) . ' days');
}

function to_minutes(string $time): int
{
    [$h, $m] = array_map('intval', explode(':', $time));
    return $h * 60 + $m;
}

function slot_times(string $boutique, DateTimeImmutable $day): array
{
    // Общее правило для выдачи расписания и проверки записи из уже открытой формы.
    if (in_array($day->format('Y-m-d'), CLOSED_DATES, true)) {
        return [];
    }
    $rule = SCHEDULE[$boutique];
    if (!in_array((int) $day->format('w'), $rule['days'], true)) {
        return [];
    }
    $times = [];
    for ($t = to_minutes($rule['from']); $t <= to_minutes($rule['last']); $t += $rule['step']) {
        $times[] = sprintf('%02d:%02d', intdiv($t, 60), $t % 60);
    }
    return $times;
}

function available_slots(string $boutique): array
{
    $now = new DateTimeImmutable('now');
    $stmt = db()->prepare('SELECT date, time FROM bookings WHERE boutique = ? AND date BETWEEN ? AND ?');
    $stmt->execute([$boutique, today()->format('Y-m-d'), last_day()->format('Y-m-d')]);
    $taken = [];
    foreach ($stmt->fetchAll() as $row) {
        $taken[$row['date'] . ' ' . $row['time']] = true;
    }

    $dates = [];
    for ($offset = 0; $offset < DAYS_AHEAD; $offset++) {
        $day = today()->modify("+{$offset} days");
        $date = $day->format('Y-m-d');
        $times = [];
        foreach (slot_times($boutique, $day) as $time) {
            if (isset($taken["{$date} {$time}"]) || new DateTimeImmutable("{$date} {$time}") <= $now) {
                continue;
            }
            $times[] = ['time' => $time];
        }
        if ($times) {
            $dates[] = ['date' => $date, 'times' => $times];
        }
    }
    return $dates;
}

function slot_is_open(string $boutique, string $date, string $time): bool
{
    if (!isset(SCHEDULE[$boutique]) || !preg_match('/^\d{4}-\d{2}-\d{2}$/', $date) || !preg_match('/^\d{2}:\d{2}$/', $time)) {
        return false;
    }
    $day = DateTimeImmutable::createFromFormat('!Y-m-d', $date);
    if (!$day || $day->format('Y-m-d') !== $date || $day < today() || $day > last_day()) {
        return false;
    }
    if (!in_array($time, slot_times($boutique, $day), true)) {
        return false;
    }
    return new DateTimeImmutable("{$date} {$time}") > new DateTimeImmutable('now');
}

function human_date(string $date): string
{
    $day = new DateTimeImmutable($date);
    return $day->format('j') . ' ' . MONTHS[(int) $day->format('n') - 1] . ' ' . $day->format('Y') . ', ' . WEEKDAYS[(int) $day->format('w')];
}

function json_response(array $data, int $status = 200): void
{
    $json = json_encode($data, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    header('Content-Length: ' . strlen($json));
    echo $json;
}

// Отдаёт ответ браузеру и продолжает работу (отправка письма после ответа).
function finish_response(): void
{
    ignore_user_abort(true);
    if (function_exists('fastcgi_finish_request')) {
        fastcgi_finish_request();
        return;
    }
    while (ob_get_level() > 0) {
        ob_end_flush();
    }
    flush();
}

// Apache за nginx Beget может видеть адрес прокси — тогда берём адрес клиента, переданный nginx.
function client_ip(): string
{
    $ip = $_SERVER['REMOTE_ADDR'] ?? '';
    $public = filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_NO_PRIV_RANGE | FILTER_FLAG_NO_RES_RANGE);
    if ($public === false) {
        $forwarded = $_SERVER['HTTP_X_REAL_IP'] ?? '';
        if ($forwarded === '' && !empty($_SERVER['HTTP_X_FORWARDED_FOR'])) {
            $chain = explode(',', $_SERVER['HTTP_X_FORWARDED_FOR']);
            $forwarded = trim(end($chain));
        }
        if (filter_var($forwarded, FILTER_VALIDATE_IP)) {
            $ip = $forwarded;
        }
    }
    return $ip;
}

function rate_limited(string $kind, int $limit, int $window): bool
{
    $db = db();
    $now = time();
    $hash = hash_hmac('sha256', client_ip(), secret());
    $db->prepare('DELETE FROM hits WHERE at < ?')->execute([$now - HIT_RETENTION]);
    $stmt = $db->prepare('SELECT COUNT(*) FROM hits WHERE ip_hash = ? AND kind = ? AND at >= ?');
    $stmt->execute([$hash, $kind, $now - $window]);
    $count = (int) $stmt->fetchColumn();
    // Открытый курсор держит блокировку чтения: тогда INSERT ниже при параллельной записи сразу получает
    // «database is locked», не дожидаясь busy_timeout.
    $stmt->closeCursor();
    if ($count >= $limit) {
        return true;
    }
    $db->prepare('INSERT INTO hits (ip_hash, kind, at) VALUES (?, ?, ?)')->execute([$hash, $kind, $now]);
    return false;
}

function clean_text(string $value): string
{
    $value = preg_replace('/[\x00-\x1F\x7F]+/u', ' ', $value);
    return trim(preg_replace('/\s+/u', ' ', (string) $value));
}

// Возвращает [статус HTTP, ответ для booking.js].
function create_booking(array $input): array
{
    $boutique = is_string($input['boutiqueId'] ?? null) ? $input['boutiqueId'] : '';
    $date = is_string($input['date'] ?? null) ? $input['date'] : '';
    $time = is_string($input['time'] ?? null) ? $input['time'] : '';
    $name = is_string($input['name'] ?? null) ? $input['name'] : '';
    $phone = is_string($input['phone'] ?? null) ? $input['phone'] : '';

    if ($boutique === '' || $date === '' || $time === '') {
        return [400, ['ok' => false, 'message' => 'Выберите бутик, дату и время.']];
    }
    if (!slot_is_open($boutique, $date, $time)) {
        if (in_array($date, CLOSED_DATES, true)) {
            return [409, ['ok' => false, 'message' => 'С 31 декабря по 2 января оба бутика закрыты. Выберите другую дату.']];
        }
        return [409, ['ok' => false, 'message' => 'Это время уже недоступно. Выберите другое.']];
    }
    if (!preg_match('//u', $name) || !preg_match('//u', $phone)) {
        return [400, ['ok' => false, 'message' => 'Проверьте имя и телефон.']];
    }
    $name = clean_text($name);
    if ($name === '') {
        return [400, ['ok' => false, 'message' => 'Укажите имя.']];
    }
    if (mb_strlen($name) > 80) {
        return [400, ['ok' => false, 'message' => 'Имя слишком длинное.']];
    }
    $phone = clean_text($phone);
    $digits = strlen(preg_replace('/\D/', '', $phone));
    if ($digits < 10 || $digits > 15 || !preg_match('/^[0-9+()\-. ]+$/', $phone)) {
        return [400, ['ok' => false, 'message' => 'Проверьте номер телефона.']];
    }
    if (($input['consent'] ?? false) !== true) {
        return [400, ['ok' => false, 'message' => 'Нужно согласие на обработку персональных данных.']];
    }
    $marketing = ($input['marketingConsent'] ?? false) === true;
    // Неизвестная модель не мешает записи — запись просто без примерки.
    $product = is_string($input['sku'] ?? null) && $input['sku'] !== '' ? catalog_product($input['sku']) : null;
    $source = clean_source($input['source'] ?? null);

    $stmt = db()->prepare('INSERT INTO bookings (boutique, date, time, name, phone, marketing_consent, consent_version, created_at, mail_next_at,
        sku, sku_title, utm_source, utm_medium, utm_campaign, referrer_host, landing_path)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)');
    try {
        $stmt->execute([
            $boutique, $date, $time, $name, $phone, $marketing ? 1 : 0, CONSENT_VERSION, date('Y-m-d H:i:s'), time(),
            $product['sku'] ?? null, $product['title'] ?? null,
            $source['utm_source'], $source['utm_medium'], $source['utm_campaign'], $source['referrer_host'], $source['landing_path'],
        ]);
    } catch (PDOException $e) {
        if (strpos($e->getMessage(), 'UNIQUE') !== false) {
            return [409, ['ok' => false, 'message' => 'Это время уже заняли. Выберите другое.']];
        }
        throw $e;
    }

    return [200, [
        'ok' => true,
        'booking' => [
            'boutiqueId' => $boutique,
            'boutiqueName' => BOUTIQUES[$boutique]['name'],
            'date' => $date,
            'time' => $time,
            'name' => $name,
            'phone' => $phone,
            'marketingConsent' => $marketing,
            'sku' => $product['sku'] ?? null,
            'title' => $product['title'] ?? null,
        ],
    ]];
}

function booking_message(array $row): array
{
    $boutique = BOUTIQUES[$row['boutique']] ?? ['name' => $row['boutique'], 'address' => ''];
    $day = new DateTimeImmutable($row['date']);
    $subject = sprintf('Запись: %s, %s %s, %s — %s', str_replace('REFACED ', '', $boutique['name']), $day->format('j'), MONTHS[(int) $day->format('n') - 1], $row['time'], $row['name']);
    $created = DateTimeImmutable::createFromFormat('Y-m-d H:i:s', $row['created_at']);
    $lines = [
        'Новая запись на диагностику с сайта refaced.ru',
        '',
        'Бутик: ' . $boutique['name'] . ($boutique['address'] !== '' ? ' (' . $boutique['address'] . ')' : ''),
        'Дата: ' . human_date($row['date']),
        'Время: ' . $row['time'],
        'Имя: ' . $row['name'],
        'Телефон: ' . $row['phone'],
        'Согласие на рассылку: ' . ($row['marketing_consent'] ? 'да' : 'нет'),
    ];
    if (!empty($row['sku_title'])) {
        $lines[] = sprintf('Хочет примерить: %s (арт. %s), в наличии: %s', $row['sku_title'], $row['sku'], stock_line(catalog_product((string) $row['sku'])));
    }
    $source = [];
    foreach (['utm_source', 'utm_medium', 'utm_campaign'] as $key) {
        if (!empty($row[$key])) {
            $source[] = "{$key}={$row[$key]}";
        }
    }
    if (!empty($row['referrer_host'])) {
        $source[] = 'с сайта ' . $row['referrer_host'];
    }
    if ($source) {
        $lines[] = 'Откуда пришёл: ' . implode(', ', $source);
    }
    $lines[] = 'Создана: ' . ($created ? $created->format('d.m.Y H:i') : $row['created_at']) . ' (МСК)';
    $lines[] = 'Номер записи: ' . $row['id'];
    return [$subject, implode("\r\n", $lines) . "\r\n"];
}

function encode_header(string $name, string $value): string
{
    if (function_exists('mb_encode_mimeheader')) {
        return mb_encode_mimeheader($value, 'UTF-8', 'B', "\r\n", strlen($name) + 2);
    }
    return '=?UTF-8?B?' . base64_encode($value) . '?=';
}

function smtp_read($socket): array
{
    $reply = '';
    while (($line = fgets($socket, 1024)) !== false) {
        $reply .= $line;
        if (strlen($line) < 4 || $line[3] === ' ') {
            break;
        }
    }
    if ($reply === '') {
        $meta = stream_get_meta_data($socket);
        throw new RuntimeException($meta['timed_out'] ? 'SMTP: нет ответа (таймаут)' : 'SMTP: соединение закрыто');
    }
    return [(int) substr($reply, 0, 3), trim($reply)];
}

function smtp_step($socket, ?string $command, array $expect, string $label): void
{
    if ($command !== null && fwrite($socket, $command . "\r\n") === false) {
        throw new RuntimeException("SMTP {$label}: не удалось отправить команду");
    }
    [$code, $reply] = smtp_read($socket);
    if (!in_array($code, $expect, true)) {
        throw new RuntimeException("SMTP {$label}: " . mb_substr($reply, 0, 200));
    }
}

function smtp_send(array $config, string $subject, string $body, string $messageId): void
{
    $host = $config['smtp_host'];
    $port = (int) $config['smtp_port'];
    $from = trim($config['mail_from']);
    $to = trim($config['mail_to']);
    $user = trim($config['smtp_user']) !== '' ? trim($config['smtp_user']) : $from;
    $scheme = $config['smtp_secure'] === 'ssl' ? 'ssl' : 'tcp';
    $context = stream_context_create(['ssl' => ['verify_peer' => true, 'verify_peer_name' => true, 'peer_name' => $host]]);
    $socket = @stream_socket_client("{$scheme}://{$host}:{$port}", $errno, $errstr, 10, STREAM_CLIENT_CONNECT, $context);
    if (!$socket) {
        throw new RuntimeException("SMTP: нет соединения с {$host}:{$port} ({$errstr})");
    }
    stream_set_timeout($socket, 20);
    try {
        smtp_step($socket, null, [220], 'приветствие');
        smtp_step($socket, 'EHLO refaced.ru', [250], 'EHLO');
        smtp_step($socket, 'AUTH LOGIN', [334], 'AUTH');
        smtp_step($socket, base64_encode($user), [334], 'логин');
        smtp_step($socket, base64_encode($config['smtp_password']), [235], 'пароль');
        smtp_step($socket, "MAIL FROM:<{$from}>", [250], 'MAIL FROM');
        smtp_step($socket, "RCPT TO:<{$to}>", [250, 251], 'RCPT TO');
        smtp_step($socket, 'DATA', [354], 'DATA');
        $headers = [
            'Date: ' . date('r'),
            'From: ' . encode_header('From', 'Сайт REFACED') . " <{$from}>",
            "To: <{$to}>",
            'Subject: ' . encode_header('Subject', $subject),
            "Message-ID: <{$messageId}>",
            'MIME-Version: 1.0',
            'Content-Type: text/plain; charset=UTF-8',
            'Content-Transfer-Encoding: base64',
            'Auto-Submitted: auto-generated',
        ];
        $message = implode("\r\n", $headers) . "\r\n\r\n" . rtrim(chunk_split(base64_encode($body), 76, "\r\n"));
        smtp_step($socket, $message . "\r\n.", [250], 'отправка письма');
        @fwrite($socket, "QUIT\r\n");
    } finally {
        fclose($socket);
    }
}

// Отправляет письма о записях из очереди. Запись в очереди — это сама строка bookings, поэтому удалённая запись письмом не уйдёт.
function flush_mail_queue(int $limit): array
{
    $config = config();
    $db = db();
    $stats = ['ready' => mail_ready($config), 'sent' => 0, 'failed' => 0, 'error' => ''];
    if (!$stats['ready']) {
        return $stats;
    }
    $now = time();
    $due = "(mail_status = 'pending' AND mail_next_at <= :now) OR (mail_status = 'sending' AND mail_claimed_at < :stale)";
    $select = $db->prepare("SELECT id FROM bookings WHERE {$due} ORDER BY id LIMIT " . (int) $limit);
    $select->execute([':now' => $now, ':stale' => $now - MAIL_STALE_CLAIM]);
    foreach ($select->fetchAll(PDO::FETCH_COLUMN) as $id) {
        $claim = $db->prepare("UPDATE bookings SET mail_status = 'sending', mail_claimed_at = :now WHERE id = :id AND ({$due})");
        $claim->execute([':now' => $now, ':id' => $id, ':stale' => $now - MAIL_STALE_CLAIM]);
        if ($claim->rowCount() !== 1) {
            continue;
        }
        $row = $db->query('SELECT * FROM bookings WHERE id = ' . (int) $id)->fetch();
        [$subject, $body] = booking_message($row);
        try {
            smtp_send($config, $subject, $body, sprintf('booking-%d-%s@refaced.ru', $row['id'], strtotime($row['created_at'])));
            $db->prepare("UPDATE bookings SET mail_status = 'sent', mail_sent_at = ?, mail_error = NULL WHERE id = ?")
                ->execute([date('Y-m-d H:i:s'), $id]);
            $stats['sent']++;
        } catch (Throwable $e) {
            $attempts = (int) $row['mail_attempts'] + 1;
            $delay = min(3600, 60 * (2 ** min($attempts, 6)));
            $db->prepare("UPDATE bookings SET mail_status = 'pending', mail_attempts = ?, mail_next_at = ?, mail_error = ? WHERE id = ?")
                ->execute([$attempts, time() + $delay, mb_substr($e->getMessage(), 0, 300), $id]);
            $stats['failed']++;
            $stats['error'] = $e->getMessage();
            break;
        }
    }
    return $stats;
}

function cleanup(): int
{
    $db = db();
    $stmt = $db->prepare('DELETE FROM bookings WHERE date < ?');
    $stmt->execute([today()->modify(BOOKING_RETENTION)->format('Y-m-d')]);
    $db->prepare('DELETE FROM hits WHERE at < ?')->execute([time() - HIT_RETENTION]);
    return $stmt->rowCount();
}
