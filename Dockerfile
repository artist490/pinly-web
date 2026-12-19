# Один образ на два процесса: Next (фронтенд + SSR) и FastAPI (аккаунты,
# пины, соцблок). Они делят один домен: Next проксирует /api/* на бэкенд
# через rewrites, поэтому наружу нужен только порт 3000.
#
#   docker build -t pinly .
#   docker run -p 3000:3000 -v pinly-data:/app/.data -e PINLY_JWT_SECRET=... pinly

FROM node:22-bookworm-slim AS base
ENV NEXT_TELEMETRY_DISABLED=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# ffmpeg нужен видеозагрузкам: ffprobe снимает длительность и размеры кадра,
# ffmpeg кадрирует постер — без него обложкой ролика становится сам .mp4, и
# превью в мессенджере остаётся пустым.
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip python3-venv tini ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# --- зависимости (отдельным слоем: меняются реже исходников) ---
COPY package.json package-lock.json ./
RUN npm ci

COPY backend/requirements.txt backend/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install -r backend/requirements.txt

# --- сборка фронтенда ---
# NEXT_PUBLIC_* инлайнится в бандл на этапе `npm run build`, поэтому домен
# нужно передать build-аргументом (docker build --build-arg ...): `-e` при
# docker run на уже собранный образ не влияет. PINLY_REQUIRE_SITE_URL
# пробрасывается как есть: по умолчанию пуст и сборка без домена работает,
# а с `--build-arg PINLY_REQUIRE_SITE_URL=1` падает, если домен не задан.
ARG NEXT_PUBLIC_SITE_URL=""
ARG PINLY_REQUIRE_SITE_URL=""
COPY . .
ENV NEXT_PUBLIC_SITE_URL=${NEXT_PUBLIC_SITE_URL} \
    PINLY_REQUIRE_SITE_URL=${PINLY_REQUIRE_SITE_URL}
RUN npm run build

# --- запуск ---
ENV PATH="/opt/venv/bin:$PATH" \
    ACCOUNTS_BACKEND_URL=http://127.0.0.1:8000 \
    PINLY_DATA_DIR=/app/.data \
    PINLY_CACHE_DIR=/app/.cache \
    NODE_ENV=production \
    HOME=/home/node

# .data переживает контейнер — база аккаунтов и загруженные пины
VOLUME ["/app/.data"]
EXPOSE 3000

COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
# Контейнер не должен работать root: пробитый ffmpeg/парсер получает только
# права node, а не весь хост.
# .cache создаётся при импорте backend/cache.py: без прав под USER node
# бэкенд падает с PermissionError. Каталог заводим и отдаём node заранее.
RUN chmod +x /usr/local/bin/entrypoint.sh \
    && mkdir -p /app/.data /app/.cache \
    && chown -R node:node /app/.data /app/.next /app/.cache

# tini — чтобы сигналы доходили до обоих процессов и контейнер останавливался чисто
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]

# Оркестратор видит «жив ли сайт», а не «жив ли процесс»: Next отдаёт главную
# только когда готов, а бэкенд отвечает на /healthz. Проверяем оба — иначе
# контейнер с упавшим FastAPI выглядел бы здоровым.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:3000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" \
  && node -e "fetch('http://127.0.0.1:8000/healthz').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

# Непривилегированный пользователь из базового образа node.
USER node
