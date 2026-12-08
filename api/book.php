<?php
// POST api/book.php, JSON {boutiqueId, date, time, name, phone, consent, marketingConsent, website, sku, source}
// → {"ok": true, "booking": {...}} или {"ok": false, "message": "..."}. Поле website — ловушка для ботов, у людей пустое.
// sku — модель для примерки (проверяется по каталогу), source — источник перехода из assets/js/source.js.

define('REFACED_API', true);
require __DIR__ . '/lib/bootstrap.php';

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Allow: POST');
    json_response(['ok' => false, 'message' => 'Метод не поддерживается.'], 405);
    exit;
}

$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
$host = strtolower(explode(':', $_SERVER['HTTP_HOST'] ?? '')[0]);
if ($origin !== '' && strtolower((string) parse_url($origin, PHP_URL_HOST)) !== $host) {
    json_response(['ok' => false, 'message' => PHONE_FALLBACK], 403);
    exit;
}

$created = false;
try {
    $input = json_decode((string) file_get_contents('php://input', false, null, 0, 8192), true);
    if (!is_array($input)) {
        json_response(['ok' => false, 'message' => PHONE_FALLBACK], 400);
        exit;
    }
    if (rate_limited('book', RATE_LIMIT, RATE_WINDOW)) {
        json_response(['ok' => false, 'message' => 'Слишком много попыток. Попробуйте позже или позвоните нам: 8 (800) 500-50-43.'], 429);
        exit;
    }
    if (!is_string($input['website'] ?? '') || trim($input['website'] ?? '') !== '') {
        json_response(['ok' => false, 'message' => PHONE_FALLBACK], 400);
        exit;
    }
    [$status, $result] = create_booking($input);
    $created = $result['ok'];
    json_response($result, $status);
} catch (Throwable $e) {
    error_log('refaced booking: ' . $e->getMessage());
    json_response(['ok' => false, 'message' => PHONE_FALLBACK], 500);
    exit;
}

if ($created) {
    finish_response();
    try {
        flush_mail_queue(3);
    } catch (Throwable $e) {
        error_log('refaced mail: ' . $e->getMessage());
    }
}
