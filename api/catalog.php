<?php
// Public freshness check. Only the server clock and private state decide whether work is due.
// No request parameter, URL, identity, cookie or client header enters the worker.
ini_set('display_errors', '0');
date_default_timezone_set('Europe/Moscow');
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, private, max-age=0');
header('X-Content-Type-Options: nosniff');
if ($_SERVER['REQUEST_METHOD'] !== 'GET' && $_SERVER['REQUEST_METHOD'] !== 'HEAD') {
    http_response_code(405);
    exit;
}
$private = dirname(dirname(__DIR__)) . '/.refaced-catalog';
$state = $private . '/state';
$catalog = dirname(__DIR__) . '/assets/data/catalog.json';
function catalogState($file) {
    $record = is_file($file) ? json_decode(file_get_contents($file), true) : null;
    return is_array($record) ? $record : array();
}
$today = date('d.m.Y');
$stock = catalogState($state . '/success.json');
$photos = catalogState($state . '/photos.json');
$isFresh = isset($stock['date']) && $stock['date'] === $today;
$imagesDone = isset($photos['date']) && $photos['date'] === $today && empty($photos['retry']);
$due = date('Hi') >= '0710' && (!$isFresh || !$imagesDone);
$pending = false;
if ($due && $_SERVER['REQUEST_METHOD'] === 'GET' && is_dir($state)) {
    $mutex = fopen($state . '/wake.lock', 'c+');
    if ($mutex && flock($mutex, LOCK_EX | LOCK_NB)) {
        $last = catalogState($state . '/wake.lock');
        $attempt = isset($last['day']) && $last['day'] === $today ? (int)$last['attempt'] : 0;
        // Daily admission control across visitors and scheduled checks, including during outages.
        if ($attempt < 8 && (!$attempt || time() - (int)$last['at'] >= 3600) && function_exists('exec')) {
            $last = array('day'=>$today, 'attempt'=>$attempt+1, 'at'=>time());
            ftruncate($mutex, 0);
            rewind($mutex);
            fwrite($mutex, json_encode($last));
            fflush($mutex);
            $cmd = 'cd ' . escapeshellarg($private) .
                ' && (umask 077; /usr/bin/timeout 540 /usr/bin/python3 -Bs scripts/catalog_daily.py ' .
                '</dev/null >state/last-run.log 2>&1) >/dev/null 2>&1 &';
            exec($cmd);
        }
        $pending = !empty($last['at']) && time() - (int)$last['at'] < 550;
        flock($mutex, LOCK_UN);
    }
    if ($mutex) fclose($mutex);
}
echo json_encode(array(
    'updatedAt'=>isset($stock['date']) ? $stock['date'] : null,
    'photoCheck'=>isset($photos['date']) ? $photos['date'] : null,
    'photoQueuePending'=>!empty($photos['retry']),
    'refreshing'=>$pending,
    'version'=>is_file($catalog) ? filemtime($catalog).'-'.filesize($catalog) : null
));
