<?php
/*
 * FSX Weather Live - live flight API.
 *
 *   POST api.php   (header X-API-Key)   the desktop app sends the aircraft's state and new track points
 *   GET  api.php?flight=ID&gen=G&n=N    anyone reads a flight (without "flight": the latest one)
 *        &v=VISITOR                     counts that visitor as watching; with &bye=1, as gone
 *
 * No database: each flight is one JSON file in data/, deleted after "keep_hours".
 */

const MAX_BODY = 1048576;     // bytes accepted in one POST
const MAX_POINTS = 5000;      // track points kept per flight
const LIVE_SECONDS = 20;      // without news for this long, a flight is no longer live
const VIEWER_SECONDS = 10;    // a visitor not heard from for this long has left (the page asks every 3)
const MAX_VIEWERS = 2000;     // visitors remembered per flight
const DATA = __DIR__ . '/data';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

function reply($body, $code = 200) {
    http_response_code($code);
    echo json_encode($body);
    exit;
}

function valid_id($id) {
    return is_string($id) && preg_match('/^[A-Za-z0-9-]{8,40}\z/', $id);
}

function flight_file($id) {
    return DATA . "/flight-$id.json";
}

function read_json($path) {
    $text = @file_get_contents($path);
    $data = $text === false ? null : json_decode($text, true);
    return is_array($data) ? $data : null;
}

// Written to a temporary file first, so a visitor never reads half a file.
function write_json($path, $data) {
    $tmp = $path . '.' . bin2hex(random_bytes(4)) . '.tmp';
    if (@file_put_contents($tmp, json_encode($data)) === false || !@rename($tmp, $path)) {
        @unlink($tmp);
        reply(['error' => 'cannot write in data/ (check the folder permissions)'], 500);
    }
}

// Notes that a visitor is watching a flight (or has left) and returns how many are.
function count_viewers($id, $visitor, $leaving) {
    $f = @fopen(DATA . "/viewers-$id.json", 'c+');
    if (!$f || !flock($f, LOCK_EX)) {
        return null;                              // the flight is still shown, just without the count
    }
    $seen = json_decode((string)stream_get_contents($f), true);
    $now = time();
    $seen = array_filter(is_array($seen) ? $seen : [], function ($t) use ($now) { return $now - $t <= VIEWER_SECONDS; });
    if ($leaving) {
        unset($seen[$visitor]);
    } elseif ($visitor !== null && (isset($seen[$visitor]) || count($seen) < MAX_VIEWERS)) {
        $seen[$visitor] = $now;
    }
    ftruncate($f, 0);
    rewind($f);
    fwrite($f, json_encode((object)$seen));
    fclose($f);
    return count($seen);
}

$config = is_file(__DIR__ . '/config.php') ? require __DIR__ . '/config.php' : [];
$keep = max(1, (float)($config['keep_hours'] ?? 24)) * 3600;

// ---------- the desktop app sends data ----------
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $key = (string)($config['api_key'] ?? '');
    if (strlen($key) < 16 || strpos($key, 'CHANGE-ME') !== false) {
        reply(['error' => 'server not configured: copy config.sample.php to config.php and set an api_key of 16+ characters'], 503);
    }
    if (!hash_equals($key, (string)($_SERVER['HTTP_X_API_KEY'] ?? ''))) {
        sleep(1);
        reply(['error' => 'wrong api key'], 401);
    }
    $raw = file_get_contents('php://input', false, null, 0, MAX_BODY + 1);
    if (strlen($raw) > MAX_BODY) {
        reply(['error' => 'too big'], 413);
    }
    $in = json_decode($raw, true);
    if (!is_array($in) || !valid_id($in['flight'] ?? null) || !is_array($in['state'] ?? null)
            || !is_array($in['points'] ?? null) || !is_int($in['gen'] ?? null) || !is_int($in['from'] ?? null)) {
        reply(['error' => 'bad request'], 400);
    }
    $points = [];
    foreach ($in['points'] as $p) {
        // [lat, lon, alt_ft, gs_kt, unix_time]
        if (!is_array($p) || count($p) !== 5 || count(array_filter($p, function ($v) { return is_int($v) || is_float($v); })) !== 5) {
            reply(['error' => 'bad point'], 400);
        }
        $points[] = array_values($p);
    }

    if (!is_dir(DATA) && !@mkdir(DATA, 0755, true)) {
        reply(['error' => 'cannot create data/ (check the folder permissions)'], 500);
    }
    if (!is_file(DATA . '/.htaccess')) {
        @file_put_contents(DATA . '/.htaccess', "Require all denied\n");
    }
    $lock = @fopen(DATA . '/.lock', 'c');
    if (!$lock || !flock($lock, LOCK_EX)) {
        reply(['error' => 'cannot write in data/ (check the folder permissions)'], 500);
    }

    $id = $in['flight'];
    $flight = read_json(flight_file($id)) ?: ['id' => $id, 'gen' => $in['gen'], 'points' => []];
    if ($flight['gen'] !== $in['gen']) {          // the app rewrote its track: start the copy over
        $flight['gen'] = $in['gen'];
        $flight['points'] = [];
    }
    // Append only if there is no gap; otherwise the answer tells the app where to resend from.
    if ($in['from'] >= 0 && $in['from'] <= count($flight['points'])) {
        $flight['points'] = array_slice(array_merge(array_slice($flight['points'], 0, $in['from']), $points), 0, MAX_POINTS);
    }
    $flight['state'] = $in['state'];
    $flight['updated'] = time();
    write_json(flight_file($id), $flight);
    write_json(DATA . '/current.json', ['id' => $id]);

    foreach (array_merge(glob(DATA . '/flight-*') ?: [], glob(DATA . '/viewers-*') ?: []) as $old) {
        if (time() - filemtime($old) > $keep) {
            @unlink($old);
        }
    }
    reply(['ok' => true, 'gen' => $flight['gen'], 'n' => count($flight['points'])]);
}

if ($_SERVER['REQUEST_METHOD'] !== 'GET') {
    reply(['error' => 'method not allowed'], 405);
}

// ---------- visitors read a flight ----------
$id = $_GET['flight'] ?? '';
if ($id === '') {
    $id = read_json(DATA . '/current.json')['id'] ?? '';
}
$flight = valid_id($id) ? read_json(flight_file($id)) : null;
if (!$flight || time() - $flight['updated'] > $keep) {
    reply(['id' => null]);
}
$visitor = valid_id($_GET['v'] ?? null) ? $_GET['v'] : null;
$viewers = count_viewers($flight['id'], $visitor, !empty($_GET['bye']));
$n = (int)($_GET['n'] ?? 0);
if ((int)($_GET['gen'] ?? -1) !== $flight['gen'] || $n < 0 || $n > count($flight['points'])) {
    $n = 0;
}
$age = max(0, time() - $flight['updated']);
reply(['id' => $flight['id'], 'age' => $age, 'live' => $age <= LIVE_SECONDS, 'viewers' => $viewers, 'state' => $flight['state'],
       'gen' => $flight['gen'], 'from' => $n, 'points' => array_slice($flight['points'], $n)]);
