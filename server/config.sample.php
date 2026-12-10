<?php
// Copy this file to config.php (same folder) and edit it. config.php is never committed to git.
return [
    // Password the desktop app must send. Long and random, 16 characters at least. Generate one with:
    //   python -c "import secrets; print(secrets.token_urlsafe(32))"
    'api_key' => 'CHANGE-ME',

    // How long a finished flight stays on the server before it is deleted.
    'keep_hours' => 24,
];
