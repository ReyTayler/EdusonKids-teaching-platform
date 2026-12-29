# syntax=docker/dockerfile:1
#
# Production: docker build --target platform -t eduson-prod:<git-sha> .
# Для staging доступны отдельные цели app, web и bot.
# Порядок слоёв: сначала то, что меняется редко (зависимости), потом код. Docker
# переиспользует закешированные слои, пока их вход не изменился, поэтому правка
# кода не переустанавливает пакеты.

# ---------------------------------------------------------------------------
# Этап 1: сборка фронта
# ---------------------------------------------------------------------------
FROM node:24-alpine AS front
WORKDIR /src/frontend

# Сначала только манифесты: слой с npm ci пересобирается лишь при смене зависимостей.
COPY journal_django/frontend/admin-src/package.json journal_django/frontend/admin-src/package-lock.json admin-src/
COPY journal_django/frontend/teacher-src/package.json journal_django/frontend/teacher-src/package-lock.json teacher-src/
RUN cd admin-src && npm ci --no-audit --no-fund \
 && cd ../teacher-src && npm ci --no-audit --no-fund

# Теперь исходники. Admin — первым: teacher берёт общий код из admin-src (alias @shared).
COPY journal_django/frontend/ ./
RUN cd admin-src && npm run build \
 && cd ../teacher-src && npm run build

# ---------------------------------------------------------------------------
# Этап 2: приложение (Django + gunicorn)
# ---------------------------------------------------------------------------
FROM python:3.11-slim-bookworm AS app

# Не писать .pyc, не буферизовать вывод (логи сразу видны в docker logs).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production \
    TZ=Europe/Moscow

# tzdata — чтобы TZ=Europe/Moscow реально действовал (статус урока считается по МСК).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

# Отдельный непривилегированный пользователь: процесс в контейнере не root.
RUN groupadd --system --gid 1000 eduson \
 && useradd --system --uid 1000 --gid eduson --home-dir /app --shell /usr/sbin/nologin eduson

WORKDIR /app
COPY journal_django/requirements.txt .
RUN pip install -r requirements.txt

# Код бэкенда. Фронт-исходники и node_modules сюда не нужны (.dockerignore их режет).
COPY --chown=eduson:eduson journal_django/ ./

# Каталог файлов базы знаний (в compose на него монтируется том media).
# НЕ /media: это системный каталог Linux (cdrom/floppy/usb, владелец root) —
# том, заполненный из него, достаётся root, и приложение не может писать файлы.
# Пустой том Docker заполняет содержимым и правами каталога из образа
# контейнера, который смонтировал его первым, поэтому /srv/media с тем же
# владельцем (uid 1000) есть и в образе nginx ниже.
RUN mkdir -p /srv/media && chown eduson:eduson /srv/media

USER eduson
EXPOSE 8000

# 1 процесс + 2 потока — минимум для staging. Слушаем TCP внутри сети compose:
# наружу порт не публикуется, снаружи доступен только nginx.
CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "1", "--threads", "2", \
     "--timeout", "60", \
     "--access-logfile", "-", "--error-logfile", "-"]

# ---------------------------------------------------------------------------
# Этап 3: nginx со статикой фронта
# ---------------------------------------------------------------------------
FROM nginx:1.27-alpine AS web

# openssl — выпустить самоподписанный сертификат при первом старте (staging без домена).
# /srv/media — точка монтирования тома с файлами базы знаний; владелец uid 1000
# (= пользователь eduson приложения), см. комментарий в этапе app.
#
# nginx — в группе приложения (gid 1000): оригиналы загрузок приложение пишет
# с правами 0640 (apps/knowledge/storage.py, STORED_FILE_MODE) — читать их
# может только группа. Это та же схема, что на проде (nginx в группе www-data).
# Без группы nginx отвечал 403 на оригинал картинки, а webp-варианты (0644) отдавал.
RUN apk add --no-cache openssl \
 && mkdir -p /srv/media && chown 1000:1000 /srv/media \
 && addgroup -g 1000 eduson && addgroup nginx eduson

# Тот же каталог, что и в приложении (/app = journal_django): общий сниппет статики
# проекта (deploy/nginx/snippets/journal-static.conf) опирается на $app_root.
COPY journal_django/frontend/login /app/frontend/login
COPY journal_django/frontend/fonts /app/frontend/fonts
COPY journal_django/frontend/favicon.ico journal_django/frontend/favicon.svg /app/frontend/
COPY --from=front /src/frontend/admin-dist /app/frontend/admin-dist
COPY --from=front /src/frontend/teacher-dist /app/frontend/teacher-dist

COPY deploy/nginx/snippets/journal-static.conf /etc/nginx/snippets/journal-static.conf
COPY deploy/nginx/snippets/methodics-headers.conf /etc/nginx/snippets/methodics-headers.conf
COPY deploy/docker/nginx/proxy-headers.conf /etc/nginx/snippets/proxy-headers.conf
COPY deploy/docker/nginx/staging.conf /etc/nginx/conf.d/default.conf
COPY deploy/docker/nginx/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
RUN chmod +x /docker-entrypoint.d/10-self-signed-cert.sh

# ---------------------------------------------------------------------------
# Этап 4: Telegram-бот (platform/bot) — отдельный лёгкий образ без Django
# ---------------------------------------------------------------------------
# Бот — отдельный процесс (long polling). Он ходит в журнал по сети compose
# (http://app:8000), наружу не публикуется и не знает про Django: ни кода журнала,
# ни его зависимостей здесь нет.
FROM python:3.11-slim-bookworm AS bot

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Moscow

# tzdata — чтобы TZ=Europe/Moscow реально действовал (время в ответах бота — по МСК).
# Тот же непривилегированный пользователь (uid 1000), что и в образе app.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 1000 eduson \
 && useradd --system --uid 1000 --gid eduson --home-dir /bot --shell /usr/sbin/nologin eduson

WORKDIR /bot
# Сначала зависимости: слой с pip переустанавливается только при смене requirements.txt.
COPY bot/requirements.txt .
RUN pip install -r requirements.txt

# Только код бота. Тесты, .env и локальное окружение сюда не попадают (.dockerignore).
COPY --chown=eduson:eduson bot/main.py ./
COPY --chown=eduson:eduson bot/bot ./bot

USER eduson
# Логи — в stdout, их собирает Docker (ротация — в compose, логгинг по умолчанию).
CMD ["python", "main.py"]


# Один релиз для всех прикладных процессов production.
FROM app AS platform
USER root
# nginx читает закрытые файлы 0640 через группу приложения на read-only томе media.
RUN apt-get update \
 && apt-get install -y --no-install-recommends nginx-light \
 && sed -i 's/^user www-data;$/user www-data eduson;/' /etc/nginx/nginx.conf \
 && grep -qx 'user www-data eduson;' /etc/nginx/nginx.conf \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default
COPY --from=web /app/frontend/ /app/frontend/
COPY --from=web /etc/nginx/snippets/ /etc/nginx/snippets/
# У бота своя версия httpx. Только процесс бота добавляет этот путь в PYTHONPATH.
COPY --from=bot /usr/local/lib/python3.11/site-packages/ /bot/vendor/
COPY --from=bot /bot/ /bot/
COPY deploy/scripts/telegram-relay.py /relay.py
USER eduson
