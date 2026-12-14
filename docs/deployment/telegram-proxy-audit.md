# Аудит Telegram-проксирования: Eduson Kids

Дата: 2026-12-08. Проверена локальная platform; production сведения — из задания.
Много существующих незавершённых правок ролей/UI/методик/infra не перезаписаны.

## Файлы и изменения

Изучены Dockerfile/.dockerignore, deploy/docker compose.prod/server/staging,
deploy-staging.sh/rebuild.ps1, ansible-staging, bot целиком (runtime/requirements/tests),
settings/Celery/notifications, README и deployment docs, безопасные метаданные env.

Изменены .env.example, bot/.env.example, deploy/docker/.env.staging.example и
bot.env.example: официальный endpoint, необязательный HTTPS_PROXY, NO_PROXY для
соответствующего native/Docker запуска. README.md и bot/README.md содержат ссылки. В compose.prod.yml исправлены
устаревшие комментарии Worker; настройки сети не изменены. deploy-staging.sh
дополнен передачей proxy/bypass боту и предупреждением о перезаписи env при sync.
Добавлены 2 transport proxy-теста, docs/deployment/telegram-proxy.md,
telegram-proxy-proposal.md и этот отчёт.

Локальные .env/.env.staging не содержат токенов, bot.env/bot/.env отсутствуют.
В deploy/docker/.env.server токен есть: это серверный источник секретов, НЕ локальный
стенд. Значение не выводилось; polling/compose up не выполнялись; env не редактировались.
Локальный Compose уже выключает bot профилем bot — правило сохранено.

На production сохранять app.env/bot.env/db.env и TAG .env, network ID/bridge/subnet/
gateway, UFW, Xray config и drop-in. Release staging не меняет app.env/bot.env,
но sync их перезаписывает; этот скрипт нельзя применять к production. Риск потери
proxy при ручной перезаписи env устранён только в пределах передачи настроек из
staging-источника: актуальность самого источника оператор обязан сверить до sync.
Сеть production не закреплена в Compose и зависит от автоматически выбранного bridge.
Предложение external/fixed bridge описано отдельно; миграция сети не выполнена.

## Сравнение платформ

| Параметр | KOTOKOD | Eduson Kids |
|---|---|---|
| Repo | kotokod-teaching | EdusonKids-teaching-platform |
| Развёртывание | systemd, без Docker | Docker Compose, /opt/eduson-prod |
| Django локально / pin | 5.2.15 / 5.1.4 | 5.1.4 / 5.1.4 |
| Celery / Requests локально | 5.4.0 / 2.34.2 | 5.4.0 / 2.34.2 |
| Bot | отдельный kotocode-bot | platform/bot в том же repo |
| PTB / HTTPX бота | 20.7 / 0.25.2, отдельный venv | pins 20.7 / 0.25.2; тесты в совместимом venv отдельного бота |
| Telegram endpoint | официальный + альтернативный | официальный + альтернативный |
| Proxy production | 127.0.0.1:10809 | 172.26.0.1:10809 |
| Proxy source CRM | .env / EnvironmentFile трёх units | app.env, общий Compose anchor |
| Proxy source bot | systemd drop-in | bot.env |
| NO_PROXY | localhost,127.0.0.1,::1 | localhost,127.0.0.1,app,web,db,redis,bot |
| Xray unit | network-online, restart on failure | также Docker и ожидание bridge |
| Docker / UFW | loopback, отдельный allow не нужен | bridge и subnet allow, не публичный порт |
| Release | git pull, pip, restart units | образы + compose up; staging script не prod release |
| Outbox | Telegram, dedup, 5 попыток | также email родителям, отдельный транспорт |
| Основной риск | глобальный proxy; отдельный релиз бота | глобальный proxy; автогенерируемая сеть; env sync |
| Общее | один зарубежный VPN, reboot не проверен | один зарубежный VPN, reboot не проверен |

Production-версии пакетов и сеть приведены не как результаты SSH-аудита.
Версии библиотек установлены по локальным venv/pins; на VPS требуется отдельно
сравнить `pip show`/`pip check` без вывода env. Изменять зависимости вслепую нельзя.

## Что установлено по исходникам

- CRM: config/settings/base.py, config/celery.py, apps/notifications/{telegram,
  dispatcher,services,repository,models,tasks,constants,digests}, transport/dispatcher/
  enqueue/digest/API тесты. Отправка — requests.post sendMessage с timeout=5;
  env proxy наследуется. Нет собственного retry внутри HTTP-вызова.
- Outbox записывается вместе с доменной транзакцией; dedup_key защищён БД.
  dispatch блокирует строку SKIP LOCKED и держит транзакцию во время сети.
  batch=100, пауза 40 мс; временные ошибки повторяются на следующем тике,
  max=5, blocked деактивирует привязку; 429 останавливает прогон, но точное
  retry_after не сохраняется как время следующей попытки. queued не чистится,
  завершённая история ограничена. Поведение не менялось.
- Боты: main.py, bot/config.py, bot/journal_api.py, handlers, set_commands,
  requirements, tests, README; getUpdates через run_polling, исходящие через PTB.
  В PTB реально два HTTPXRequest; оба наследуют env при текущей конфигурации.
  journal_api синхронный HTTPX в async handlers: существующий риск задержек.
- Активный runtime не отправляет документы/фото и не скачивает файлы Telegram.
  main.py задаёт только base_url, base_file_url отдельно не настроен.
- Вне Telegram: бот ходит HTTPX к внутреннему Django API, healthcheck Compose
  использует urllib.request; NO_PROXY нужен также при наличии HTTP_PROXY/ALL_PROXY.
  SMTP, PostgreSQL и Redis не используют HTTPS_PROXY как HTTP-клиент.
  Wiki runtime хранит файлы локально; из кода нельзя утверждать, что S3 вызывается
  Requests из Django. KOTOKOD S3 backup — rclone в отдельном systemd unit с
  /etc/kotokod/s3-backup.env; proxy CRM ему автоматически не наследуется.
  Google Sheets KOTOKOD — googleapiclient/google-auth (httplib2 / auth transport),
  разовые backfill-команды, потенциальное наследование proxy проверять в их процессе.
  QA scripts urllib также могут учитывать окружение; не часть доставки Telegram.
  В исследованном runtime не обнаружены OpenAI/Anthropic/boto3 HTTP-клиенты.
  Это не подтверждает отсутствие внешних интеграций в непроверенном production.
- Поиск Cloudflare/Workers в исходниках, deploy и документации: устаревшие
  активные указания найдены в compose.prod.yml и заменены. Старые design/plans
  являются историческими материалами, не инструкциями для текущего production.
- Не найдено отслеживаемых .env/ключа service-account по проверенным путям;
  git log --all по этим именам в двух CRM пуст. Это не полный аудит секретов
  всей истории/удалённых веток. Локальные секретные файлы не печатались и не менялись.
  При обнаружении утечки: отозвать credential у провайдера, выдать новый,
  обновить защищённый env, перезапустить и проверить, затем согласовать очистку
  истории и клонов. Сначала ротация, затем очистка; значения не включать в отчёт.

Дополнительные существующие риски транспорта: JSON не-объект и некорректный
retry_after могут вызвать исключение вне SendResult; proxy credentials в исключении
не маскируются (маскируется только bot token). Не использовать секреты в proxy URL
до отдельного исправления; текущие Xray HTTP-входы без такой авторизации.

## Проверки и ограничения

- KOTOKOD notifications: итоговый прогон 116 passed (37.98 с), PostgreSQL test-БД,
  включая 10 transport-тестов (8 прежних + 2 новых).
- Eduson bot: 12 passed с синтетическими токенами, без initialize/run_polling.
- Отдельный KOTOKOD bot: 8 passed, без polling; pip check — без конфликтов.
- Обе CRM pip check — без конфликтов установленного окружения. Обнаружено
  расхождение KOTOKOD Django runtime/pin и конфликт Requests dev/prod pins;
  удалён только повторный dev pin, версии пакетов не изменялись.
- Обе CRM: 10 transport-проверок каждая; у Eduson дополнительно независимый
  запуск этих функций с минимальными Django settings, без БД. Проверены timeout,
  ProxyError, InvalidProxyURL, masked token, 403/429, custom endpoint, no token;
  настоящая подготовка Requests и proxy-параметры проверены fake adapter без сокетов.
- Проверено создание обоих PTB 20.7 HTTPX-транспортов с HTTPS_PROXY:
  обычные запросы и getUpdates получают AsyncHTTPProxy; API не вызывался.
- Bash -n staging script — успешно. Синтетическое формирование bot.env:
  6 assertions, proxy/custom NO_PROXY/default endpoint/alternative endpoint/
  empty proxy/default Docker bypass; никакого SSH.
- compose.prod/server/staging.yml config --quiet с временными синтетическими env/TAG — успешно;
  без запуска контейнеров. git diff --check изменённых файлов — успешно.
- Sandbox первоначально запретил localhost:5432 (WinError 10013); проверки БД
  повторены с разрешённым доступом к локальной тестовой PostgreSQL.
- Публичный Telegram API с Windows: curl HEAD с --noproxy * вернул HTTP 302;
  без токена и сообщений. Это подтверждает текущую локальную доступность
  (возможен системный VPN), не подтверждает доставку Bot API.
- Реальный proxy/VPN, getMe, getUpdates, доставка в чат,
  production external API, UFW и reboot не выполнялись: нет выделенного тестового
  токена/локального Xray и разрешения на production. Для сетевой проверки выделить
  тестового бота, отдельный чат, синтетическую БД и контролируемый proxy stub;
  проверить direct/proxy, отключение proxy, таймаут и отсутствие влияния на обычный HTTPS.
  Моки доказывают обработку и конфигурацию, но не доступность сети и VPN.
- Ни задачи рассылки, ни локальные worker/beat/bot не запускались. Secret env не
  копировались в Git. Production, его сеть, Xray, UFW и drop-in не менялись.
  Не выполнялись commit, push, fetch или deploy; состояние remote отдельно не сверялось.

## План дальнейших работ

[Проект TELEGRAM_PROXY_URL](telegram-proxy-proposal.md) содержит перечень изменений
Requests/HTTPX/PTB обоих клиентов, ограничения версии 20.7, совместимость absent/empty,
этапы выкатки и отката, изоляцию остальных HTTP-интеграций, мониторинг и резервный VPN.
Архитектурный переход и инфраструктурные улучшения НЕ реализованы.

Полный набор Eduson запущен с --maxfail=1: 4228 collected, 3617 passed,
1 failed, 116 warnings, 788.29 с. Остановка на
apps/core/tests/test_permissions.py::test_is_superadmin:
AttributeError: SimpleNamespace has no attribute pk в access_roles/services.py:_resolved_access.
Тест создаёт старый mock user без pk, текущая реализация ролей обращается к account.pk.
core/permissions.py уже был изменён, access_roles/ уже существовал как untracked до
начала этой задачи; Telegram-правки их не затрагивают. Исправление ролей/их тестов
не включено в эту работу. После остановки оставшиеся 610 собранных тестов не выполнены.
Новые 2 transport-теста добавлены после collection этого полного запуска и проверены
отдельно в составе всех 10 функций с минимальными settings, без БД и сети.
Таким образом, зелёный полный suite Eduson НЕ подтверждён. Для завершения общего
regression gate исправить совместимость mock/ролей в их отдельной работе и повторить
полный pytest на изолированной eduson_test. Предупреждения — naive datetime в
существующих scheduling-тестах; runtime времени в этой работе не менялся.


Обновление на 14 декабря 2026 года описано в [актуальном runbook](telegram-proxy.md).
Результаты выше относятся к исходному аудиту и проверкам на дату его составления.
