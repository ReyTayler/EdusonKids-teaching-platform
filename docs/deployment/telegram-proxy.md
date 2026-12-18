# Telegram через Xray: Eduson Kids

Актуализация 2026-12-08. Код и локальное окружение проверены; данные production
приведены по заданию владельца, без подключения к VPS. Деплой требует отдельного согласования.

## Рабочая схема Worker и Xray

Клиенты CRM и процесса бота обращаются к relay по внутреннему
`TELEGRAM_API_BASE`. Relay вызывает `getMe` на Worker напрямую. Если проверка
не прошла, следующий вызов Bot API идёт через HTTP-прокси Xray к
`https://api.telegram.org`. Успех проверки кешируется на 15 секунд, отказ —
на 30 секунд. После восстановления Worker автоматически становится основным.

Worker должен принимать путь `/bot<token>/<method>` только для своего
`BOT_TOKEN` и пересылать запрос с исходным методом и телом на
`api.telegram.org`. Храните `BOT_TOKEN` как секрет Cloudflare, отдельно
для каждой платформы. Запрос с фиктивным токеном должен вернуть 404. При
ротации обновите токен CRM, бота и Worker, затем пересчитайте SHA-256 токена
для relay и перезапустите затронутые процессы.

Настройки relay задаются переменными `TELEGRAM_RELAY_WORKER` (HTTPS origin
своего Worker), `TELEGRAM_RELAY_VPN` (HTTP-адрес Xray),
`TELEGRAM_RELAY_TOKEN_SHA256` и `TELEGRAM_RELAY_LISTEN` (по умолчанию loopback,
порт 18089). Прямой клиент Worker игнорирует proxy-переменные процесса.
VPN использует явно заданный прокси. В `NO_PROXY` клиентов включите локальный
адрес relay, а в Docker также имя его сервиса.

При транспортной ошибке или 5xx Worker relay помечает маршрут недоступным для
следующего запроса. Текущий вызов повторно не отправляется внутри relay:
после таймаута результат отправки может быть неизвестен. Политика повторов
в CRM действует отдельно. Polling ведёт тот же процесс бота, а relay выбирает
маршрут для очередного `getUpdates`.

Для проверки вызовите `getMe` через relay и отдельно через действующий Xray.
Убедитесь, что у бота есть успешные `getUpdates`, а CRM отвечает на /health.
В журнале relay ищите `route=worker` и `route=vpn`, метод и HTTP-статус.
Журнал не выводит токен или полный URL. Восстанавливайте резервный VPN
по разделу «Бэкап, смена VPN и откат» и после замены повторите `getMe`
через Xray.

Сервис `telegram-relay` работает внутри Compose без опубликованного порта.
Адрес `http://telegram-relay:18089` задан для app, worker и bot. Релиз размещён
в `/opt/eduson-prod/releases/telegram-hybrid-verified`. Исходный override
сохранён рядом как `previous-compose.override.yml`. Текущий override
также сохраняет отдельные образы app и web с кнопкой ручного повтора.
При следующем релизе сверяйте обе части override и текущую сеть.

Для отката сверьте резервный override с последующими изменениями и
восстановите вариант без relay, сохранив актуальные образы и настройки.
Пересоздайте app, worker и bot командой
`docker compose up -d --no-deps app worker bot`. Проверьте `getMe` через
Xray и /health. Остановите контейнер relay. Если сервис уже удалён из
override, его можно остановить по имени `eduson-prod-telegram-relay-1`.
Сеть и env-файлы сохраняются. Для диагностики используйте
`docker compose logs telegram-relay`.


## Базовая схема прямого подключения через Xray

`app / worker / beat / bot → HTTP Xray на Docker-шлюзе → VLESS REALITY → Telegram`.
Cloudflare Workers заменены из-за сетевой недоступности с VPS. Альтернативный
TELEGRAM_API_BASE поддерживается и не обязан быть Worker.

В `/opt/eduson-prod/app.env` и `bot.env`:

```dotenv
TELEGRAM_API_BASE=https://api.telegram.org
HTTPS_PROXY=http://172.26.0.1:10809
NO_PROXY=localhost,127.0.0.1,app,web,db,redis,bot
```

Compose передаёт app.env через общий anchor app/migrate/worker/beat, bot.env — боту.
Изменения env требуют пересоздания контейнеров; restart не перечитывает env_file.
Нельзя копировать эти значения в локальные файлы автоматически.
HTTPS_PROXY глобален: сторонний HTTPS тоже зависит от процесса Xray, хотя идёт direct.

## Xray, сеть и systemd

Установлен Xray 26.11.9. При обновлении приложения его не переустанавливать.
Для нового VPS: получить официальный архив XTLS/Xray-core нужной архитектуры,
проверить опубликованные контрольные суммы, установить `/usr/local/bin/xray`,
создать `/usr/local/etc/xray/config.json` и systemd unit с
`ExecStart=/usr/local/bin/xray run -config /usr/local/etc/xray/config.json`.
Не исполнять удалённый installer без проверки. Секретный VLESS REALITY outbound
получать защищённым каналом; конфиг доступен только root/пользователю службы,
права согласовать с upstream unit. Полную приватную конфигурацию в Git не хранить.

HTTP inbound: tag `http-docker`, listen `172.26.0.1`, port `10809`, protocol `http`.
SOCKS5 уже есть на 127.0.0.1:10808 и 172.26.0.1:10808, приложению он не нужен.
Порядок routing rules:

```json
[
 {"type":"field","inboundTag":["http-docker"],"domain":["full:api.telegram.org"],"outboundTag":"proxy"},
 {"type":"field","inboundTag":["http-docker"],"outboundTag":"direct"}
]
```

Outbounds `proxy` (приватный VLESS REALITY) и `direct` (freedom) обязательны.
Этот фрагмент не заменяет config.json. Если используются SOCKS inbounds,
их политику маршрутизации проверять отдельно: эти правила касаются только HTTP-входа.

Сеть `eduson-prod_default`: 172.26.0.0/16, gateway 172.26.0.1,
bridge `br-9f4fa0c83333`. В UFW разрешён вход к proxy только из этой сети.
При восстановлении после проверки фактического bridge использовать адресное правило,
например `ufw allow in on br-9f4fa0c83333 from 172.26.0.0/16 to 172.26.0.1 port 10809 proto tcp`.
Существующие SOCKS-правила сохранить и проверить отдельно. Не разрешать порт публично;
проверить доступ с контейнера и недоступность с внешнего узла. Docker может обходить
часть правил UFW для опубликованных портов: proxy-порт не публиковать через Compose.

`/etc/systemd/system/xray.service.d/20-eduson-production.conf`:

```ini
[Unit]
Wants=network-online.target docker.service
After=network-online.target docker.service
StartLimitIntervalSec=0
[Service]
ExecStartPre=/bin/sh -c 'until ip -4 addr show dev br-9f4fa0c83333 2>/dev/null | grep -q "172.26.0.1/"; do sleep 2; done'
Restart=on-failure
RestartSec=10s
RestartPreventExitStatus=
TimeoutStartSec=120s
```

Проверка кандидата: `xray run -test -config <candidate>`, затем в согласованное
окно daemon-reload, enable/start или restart; проверить listen, UFW, запрос из worker.
Если сеть отсутствует, ExecStartPre ждёт и упирается в TimeoutStartSec, затем повторяет
запуск. Это не исправляет удаление сети или переименование bridge.

## Обновление без потери инфраструктуры

Релиз production: сохранить app.env/bot.env/db.env и Compose `.env` (TAG), проверить
существующую сеть через `docker network inspect eduson-prod_default` (вывод не публиковать).
Сохранить gateway, subnet, bridge, network ID. Обновлять образ и выполнять
`docker compose up -d --wait --wait-timeout 300` в прежнем проекте и с прежним Compose.
Не делать `down`, `down -v`, `network prune`, `system prune`, не менять project name.
После обновления сравнить сеть и проверить Xray/контейнеры/Telegram. Обычный up
сохраняет существующую сеть, но это не гарантия при изменении network-конфигурации.
UFW и Xray не входят в Dockerfile и штатную пересборку приложения.

В репозитории нет универсального production-release скрипта: deploy-staging.sh
жёстко предназначен для `/opt/eduson-staging` и образов eduson-staging.
Его release не перезаписывает app.env/bot.env, но sync перезаписывает их из
локального .env.server. После актуализации sync передаёт HTTPS_PROXY и NO_PROXY
боту; перед sync сохранить серверные файлы и сверить локальный источник.
НЕ использовать staging sync как production-деплой. Release также перезаписывает
Compose `.env` значением TAG: дополнительные настройки в этом файле будут потеряны.
Локальный rebuild.ps1 выполняет up --build и image prune, сеть не удаляет.
Ansible staging — отдельный инструмент, его инфраструктурные изменения требуют проверки.

Текущий compose.prod.yml сеть default явно не фиксирует. Предложение, НЕ применённое:
сначала привязать default как external к уже существующей eduson-prod_default
(без пересоздания), отдельно проверить edge-сеть. External защищает от compose down,
но не от удаления незанятой сети через network prune. Долгосрочно в отдельное окно
создать выделенную external bridge-сеть с согласованными subnet/gateway и
`com.docker.network.bridge.name=br-eduson-tg`, перевести контейнеры, Xray, UFW и
ExecStartPre вместе. До этого проверить пересечения подсетей. Одно изменение ipam
в рабочем Compose не является безопасной миграцией. Действующая сеть не изменена.

## Windows / Docker Desktop

Официальный API + пустой HTTPS_PROXY — базовый режим. Системный VPN допустим,
но его доступность из контейнера проверяется отдельно от браузера Windows.
Для локального proxy в контейнере использовать `http://host.docker.internal:<порт>`;
127.0.0.1 указывает на сам контейнер. Прокси должен принимать соединения Docker,
ограниченные firewall; публичный доступ не открывать. NO_PROXY — как в Docker-шаблонах.
Без Docker: свой локальный HTTP-прокси и NO_PROXY=localhost,127.0.0.1,::1.
Окружение родительского процесса имеет приоритет над dotenv; для прямого теста
проверять HTTP_PROXY/HTTPS_PROXY/ALL_PROXY, lowercase и системный proxy Windows.

В локальных .env и .env.staging токены пусты; в .env.server токен задан, этот файл
НЕ использовать для локального запуска. bot.env и bot/.env отсутствуют. Секреты
не менялись. Bot по умолчанию выключен профилем bot в локальном Compose.
Не включать профиль и не запускать beat/dispatch на боевых данных; только отдельный
тестовый токен и синтетическая БД. Одним токеном polling запускает один процесс.

## Проверки и диагностика

Без токена безопасно проверить CONNECT/TLS и ответ публичного endpoint:
`curl --proxy http://172.26.0.1:10809 --noproxy '' --connect-timeout 5 --max-time 15 -I https://api.telegram.org`.
Это проверка сети, не доставки и не валидности токена. Прямой путь:
`curl --noproxy '*' --connect-timeout 5 --max-time 15 -I https://api.telegram.org`.
Для getMe читать тестовый токен из окружения внутри Python; не помещать его в
командную строку curl, shell history, логи или скриншоты.

Фактическую доставку проверять отдельным тестовым ботом и контролируемым чатом:
создать одно синтетическое уведомление в изолированной БД, проверить queued → sent,
получение сообщения и отсутствие дубликата. Не разгребать боевую очередь.
В production после согласования проверить CRM и команды бота на служебном аккаунте.
По заданию владельца Eduson: доставка и перезапуск Xray проверены; reboot VPS
ещё не проверен. В этом аудите production не проверялся.

Connection refused: состояние Xray и listen; timeout: DNS/VPN/маршрут/доступность
сервера; 407: авторизация HTTP-прокси; 401: токен; 409: второй polling/webhook;
403 blocked: адресат, не VPN; 429: ограничение Telegram. Проверять журнал Xray и
last_error Outbox без вывода URL с токеном. После длительного сбоя временные ошибки
могут исчерпать 5 попыток — восстановление сети не повторит failed автоматически.

## Бэкап, смена VPN и откат

До обслуживания сохранить в закрытом каталоге с правами 0700: config.json, unit
и все drop-in Xray, env CRM/бота, unit бота; файлы 0600, резервная копия зашифрована,
не в Git. Зафиксировать версию Xray и firewall. При смене VPN менять только outbound
proxy в копии конфига: проверить синтаксис `xray run -test -config <candidate>`,
права и наличие тегов, затем в согласованное окно атомарно заменить конфиг,
перезапустить Xray, проверить Telegram и обычный HTTPS. При провале вернуть
сохранённый конфиг и перезапустить. Синтаксическая проверка не доказывает VPN-связь.
Откат env: восстановить файлы и перезапустить затронутые процессы; откат кода —
предыдущая версия без замены секретов. Не возвращать устаревший Worker автоматически.
После reboot проверить Xray, контейнеры app/worker/beat/bot, API и контролируемую доставку.

## Риски и предложения

Один VPN-сервер общий с KOTOKOD; ограничения подписки не подтверждены. Живой Xray
может потерять VPN без падения процесса; restart не решает это. Глобальный proxy
связывает внешние HTTPS с Xray. Reboot VPS остаётся непроверенным.
[Проект изоляции и мониторинга](telegram-proxy-proposal.md),
[аудит и проверки](telegram-proxy-audit.md).


Источники: [официальные релизы Xray](https://github.com/XTLS/Xray-core/releases),
[командная строка Xray](https://xtls.github.io/en/document/command.html),
[официальный installer](https://github.com/XTLS/Xray-install),
[Compose down](https://docs.docker.com/reference/cli/docker/compose/down/).


## Ручной повтор доставки

Администратор нажимает **Повторить** в строке недоставленного уведомления.
Запись возвращается в штатную очередь. Для доставки должны работать рассылка
и диспетчер. Повторный клик по той же записи не дублирует сообщение.


## Состояние production на 14 декабря 2026 года

Рабочий домен CRM — [new.kids-teaching.ru](https://new.kids-teaching.ru).
После сбоя общего VPN заменено исходящее подключение Xray. Прежняя конфигурация
сохранена в закрытой резервной копии на VPS. Xray и Telegram-бот перезапущены.
Реквизиты VPN хранятся на сервере.

Ручной повтор опубликован коммитом `545f179`. В production пересозданы
только app и web с тегом `545f179-notification-retry`. Их базовые образы —
`ca74d22-finance-20261204`; админка собрана из исходников работающего образа
с добавлением кнопки. Методические пособия, база, Celery, бот, env и сеть
сохранены. Миграций нет. Проверены /health, загрузка новой сборки и наличие
раздела методик в ней, API повтора и API методик без авторизации, getMe из worker.

На момент релиза ручного повтора Compose override закреплял образы app и web.
Теперь в нём также настроен relay. Порядок обновления и отката описан выше,
в разделе «Рабочая схема Worker и Xray».

На момент проверки рассылка включена, очередь пуста, 90 сообщений оставались
недоставленными. За последние сутки успешных доставок ещё не было, последний
пакет Telegram-уведомлений создан в 08:00 МСК, до восстановления VPN.
Новую рассылку для проверки не запускали. Вкладка смены VPN из CRM пока не реализована.
