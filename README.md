# Eduson Kids · Платформа онлайн-школы

В Eduson Kids преподаватели ведут журнал занятий, кураторы следят за прогрессом учеников, а руководители видят продажи, продления и выплаты. Оба кабинета работают с общим расписанием и данными об уроках.

[Запуск](docs/how-to-run.md) · [Дизайн-бук](docs/design-system.md) · [API](docs/endpoints.md) · [Расписание](docs/lesson-scheduling.md) · [Финансы](docs/finances.md)

## Как проходит занятие

1. **До урока** преподаватель открывает расписание, выбирает группу и находит материалы в методичке. В календаре видны изменения времени и замены.
2. **После занятия** преподаватель отмечает присутствующих и оставляет отзыв. Если встреча сорвалась, можно сообщить об этом куратору. В журнале также учитываются дополнительные занятия.
3. **Куратор** видит на главной странице, какие журналы осталось заполнить и какие встречи не состоялись. По сигналу преподавателя можно перенести или отменить занятие, указав причину.
4. **При продлении** менеджер проверяет остаток курса и историю ученика. В отчётах новые продажи отделены от продлений, а в выгрузке продлений указан курс.

## Рабочие кабинеты

| Раздел | Что доступно |
| --- | --- |
| Преподаватель · `/teacher` | Свои группы, календарь, посещаемость, история занятий, материалы и расчёт зарплаты |
| Учебная часть · `/admin` | Реестр куратора, карточки учеников и преподавателей, комментарии, группы, направления, план уроков, переносы и отработки |
| Продления и финансы | Воронка продлений, платежи, скидки, балансы, начисления преподавателям и выгрузки Excel |
| Работа команды | Задачи, Wiki с папками и документами, уведомления и Telegram-бот |
| Управление доступом | Приглашения, учётные записи, права сотрудников, журнал изменений и события безопасности |

Вход через `/login`. Для сотрудников предусмотрены выбор роли и второй фактор через приложение TOTP или код на почту. API проверяет права на каждую операцию. Браузер получает JWT в HttpOnly-cookie.

## Технологии

| Часть системы | Стек и исходники |
| --- | --- |
| API | Python 3.11, Django 5.1, Django REST Framework 3.15, SimpleJWT, Gunicorn · [зависимости](journal_django/requirements.txt) |
| Данные | PostgreSQL 15, django-pghistory для истории изменений, openpyxl для Excel |
| Кабинеты | React 19, TypeScript, TanStack Query 5, React Router 7, Vite · [администратор](journal_django/frontend/admin-src/) и [преподаватель](journal_django/frontend/teacher-src/) |
| Интерфейс | Geist и Geist Mono, Radix UI, Lucide, TipTap для редактора Wiki |
| Фоновые задачи | Redis, Celery Worker и Beat для очередей и периодических задач |
| Уведомления | [Telegram-бот](bot/) на python-telegram-bot и [доставка через Telegram API](docs/deployment/telegram-proxy.md) |
| Развёртывание | [Docker Compose](deploy/docker/), [nginx](deploy/nginx/) для статики и проксирования API, [Dockerfile](Dockerfile) для сборки |

## Локальный запуск

Для Windows нужны Python 3.11, Node.js 24, PostgreSQL 15 и nginx. Выполняйте команды PowerShell из корня репозитория. При первом запуске создайте окружение и заполните `.env` своими значениями `DATABASE_URL` и `SECRET_KEY`.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r journal_django/requirements-dev.txt
Copy-Item .env.example .env
```

После настройки окружения создайте локальную базу и первую учётную запись. Команда `bootstrap_admin` выдаст ссылку для установки пароля и настройки второго фактора.

```powershell
createdb eduson
.venv/Scripts/python journal_django/manage.py migrate
.venv/Scripts/python journal_django/manage.py bootstrap_admin --email you@example.com
```

Соберите оба кабинета и запустите API.

```powershell
foreach ($app in 'admin-src', 'teacher-src') {
    Push-Location "journal_django/frontend/$app"
    npm ci
    npm run build
    Pop-Location
}
.venv/Scripts/python journal_django/manage.py runserver 127.0.0.1:8100
```

Во втором окне PowerShell из корня проекта запустите `./deploy/nginx/local/start-local-nginx.ps1` и откройте <http://127.0.0.1:8180/login>. Для разработки с горячей перезагрузкой выполните `npm run dev` в нужном кабинете. Vite использует порт 5183 для администратора и 5184 для преподавателя.

## Проверка изменений

Для серверных тестов нужна отдельная база `eduson_test`. Из каталога `journal_django` выполните `../.venv/Scripts/python -m pytest -q`. В каждом изменённом кабинете запустите `npm run typecheck` и `npm run build`.

## Справочники

- [Продления](docs/renewals-reference.md) и [инструкция для сотрудников](docs/renewals-user-guide.md)
- [Настройка безопасности](docs/security-guidelines.md) и [параметры окружения](.env.example)
- [Правила работы с репозиторием](AGENTS.md)

## Лицензия

Все права принадлежат владельцу. Использование, копирование и распространение допускаются только с его письменного разрешения.
