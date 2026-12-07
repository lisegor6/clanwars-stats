# Личный backend: безопасность и границы

Реализован независимый ownership backend и opt-in private Telegram router/startup.
По умолчанию feature flag отключён; это не готовый полный tracker/production release.
`village_users` не создаёт AdminUser/ClanAdmin. `village_accounts` не использует военный
кеш Player. Проверка принимает только literal True от verifier; HTTP adapter признаёт
только 200 + status "ok". SDK-контракт исследован; live/официальная authenticated schema
пока не проверены. Tokens не входят в модели, flow, callback или diagnostics.

Flow живёт 5 минут, хранит только tag/nonce/deadline/status, один активный flow на actor.
Новое начало/cancel/unlink инвалидирует старый flow, в том числе во время сети.
В БД rate limits: 10 проверок / actor и 5 / tag за 10 минут, учитываются ошибки и
сохраняются после рестарта. Verify не кешируется и автоматически не повторяется.
При неизвестной транспортной ошибке резерв flow остаётся непригодным для повторного
использования до новой явной привязки/TTL, права не появляются.

Тег сериализуется PostgreSQL advisory lock; unique partial index разрешает лишь одного
активного владельца даже при обходе сервиса. Конфликт не раскрывает Telegram ID владельца.
Разные привязки имеют разные generation, preferences не переносятся при смене владельца.
Отвязка требует подтверждения, сохраняет account/archived link; будущая account-level
история не имеет cascade от link/кланов. Migration09 добавляет observations и интервалы
изменения разделов. Unlink очищает содержимое незавершённых previews и запрещает confirm
старого generation; принятые игровые наблюдения остаются у account.

Каждая операция требует private actor с chat_id == user_id, без bots/forwards. Telegram
adapter обязан проверять источник callback message (бот и собственный private chat) и
использовать `disclosure` **до выдачи через send/render/cache и до конца операции**.
Это транзакционный account gate: начатая выдача завершается до commit unlink; после
commit старый generation не может начать выдачу. Нельзя обещать отмену уже отправленного
Telegram сообщения или удаление сохранённых пользователем копий.

Callbacks: HMAC-SHA256/96-bit truncation, version/action/village/link/10min TTL, подпись
привязана к actor/account/generation. Context-separated256-bit callback key выводится
из bot token; restart не продлевает TTL и не инвалидирует DB-bound previews. Rotation
bot token инвалидирует signed menus. Callback не заменяет DB gate. Ключ не равен raw
API/Telegram token и не сохраняется. Monthly/object/hall pagination также подписана.

В Telegram интеграции проверочный код принимается только отдельным private
flow, без persistence; сообщение удаляется best-effort, код не цитируется. Telegram bots
не E2E канал. Server API key остаётся env-only. Не отправлять пароли/Supercell ID коды.
Actual Dispatcher integration проверяется synthetic verifier/transport, не live API.
Player GET адаптер реализован по предоставленной пользователем официальной схеме;
его ответы ограничены по размеру/вложенности, транспорт не повторяет запросы и не
следует redirects. Durable queue проверяет владельца до сети и перед commit, nonce
и lease; unlink отменяет очередь. API body/error details не логируются. Одна personal
попытка в минуту на БД, отдельный client и пропуск при активной war sync снижают
нагрузку, но не гарантируют отсутствие общего server-side quota с одним API key.
Нет admin bypass. Menu listing держит actor lock до отправки, отдельные сведения —
account/generation gate ≤15s; каждый matched personal handler ограничен30s. DB/Telegram
ошибки логируются безопасным кодом без exception body/raw JSON. Disabled flag не
регистрирует personal handlers/verifier/jobs. Military startup jobs сохранены.
