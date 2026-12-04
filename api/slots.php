<?php
// GET api/slots.php?boutique=moyka → {"ok": true, "dates": [{"date": "2026-12-05", "times": [{"time": "11:00"}]}]}

define('REFACED_API', true);
require __DIR__ . '/lib/bootstrap.php';

if ($_SERVER['REQUEST_METHOD'] !== 'GET') {
    header('Allow: GET');
    json_response(['ok' => false, 'message' => 'Метод не поддерживается.'], 405);
    exit;
}

$boutique = is_string($_GET['boutique'] ?? null) ? $_GET['boutique'] : '';
if (!isset(SCHEDULE[$boutique])) {
    json_response(['ok' => false, 'message' => 'Неизвестный бутик.'], 400);
    exit;
}

try {
    json_response(['ok' => true, 'dates' => available_slots($boutique)]);
} catch (Throwable $e) {
    error_log('refaced slots: ' . $e->getMessage());
    json_response(['ok' => false, 'message' => 'Не удалось загрузить расписание.'], 500);
}
