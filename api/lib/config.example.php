<?php
// Образец. На хостинге файл лежит в ~/refaced-data/config.php — вне public_html, права 600.
// Пока mail_from или smtp_password пусты, записи сохраняются, а письма о них ждут в очереди
// и уходят автоматически (cron каждые 5 минут), как только почта заполнена.
// Проверка после заполнения: php ~/<сайт>/public_html/api/lib/admin.php send-test

return [
    'mail_to' => 'info@refaced.ru',
    'mail_from' => '',        // ящик-отправитель в Яндекс 360, план — noreply@refaced.ru
    'smtp_password' => '',    // пароль приложения этого ящика (Яндекс ID → Безопасность → Пароли приложений → Почта)
    'smtp_user' => '',        // логин SMTP; пусто — то же, что mail_from
    'smtp_host' => 'smtp.yandex.ru',
    'smtp_port' => 465,
    'smtp_secure' => 'ssl',
];
