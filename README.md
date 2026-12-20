# Pinly

[![CI](https://github.com/artist490/pinly-web/actions/workflows/ci.yml/badge.svg)](https://github.com/artist490/pinly-web/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-2fbf9b.svg)](LICENSE)

Лента картинок и видео как Pinterest, только всё своё. Без облаков, без чужих логинов, без «загрузите на наш сервер». Клонировали, две команды — и сайт работает у вас на диске.

![Лента Pinly](docs/screenshots/feed-light.png)

---

## Что это

Свой личный Pinterest. Картинки — из открытых источников (Openverse, музеи, Wikimedia, рецепты, мемы, обои). Свои фотки — на ваш диск, с ресайзом и без EXIF. Аккаунты — ваши, кука подписана вашим ключом. Никакого Google, никакого Facebook, никакого S3.

Два процесса на одном порту: Next.js (фронтенд) проксирует `/api/*` в FastAPI (бэкенд) внутри себя. Наружу — только 3000.

---

## Быстрый старт

Нужны **Node 22** и **Python3.13**.

```bash
git clone https://github.com/artist490/pinly-web && cd pinly-web
npm ci && pip install -r backend/requirements.txt
npm run dev:all
```

Откройте http://localhost:3000.

На Windows — двойной клик по `start-pinly.bat`. Он сам проверит Node и Python, доустановит зависимости, освободит порты и откроет браузер.

Если бэкенда нет — сайт всё равно открывается: лента из открытых источников, доски и лайки в `localStorage`. Это штатный режим, не костыль.

---

## Что умеет

- **Лента** — масонри-сетка, бесконечный скролл, категории, вкладка «Подписки»
- **Пин** — до 8 слайдов (картинка или видео), лайк, скачивание, комментарии, похожие
- **Свои загрузки** — drag&drop, тип файла по байтам (не по расширению), имя придумывает сервер
- **Доски** — создание, секретные доски, публичная ссылка, коллажи-превью
- **Люди** — регистрация с кодом на почту, httpOnly-сессия, профили, подписки, уведомления
- **Поиск** — по тексту и по фото (с ключом `EMBED_API_KEY`)
- **Группы** — сообщества по темам, роли, публикация в группу
- **QR-вход** — компьютер показывает код, телефон подтверждает, пароль вводить не надо
- **WB Chat-бот** — уведомления в мессенджер, админка владельца кнопками в чате
- **Авто-модерация** — локальные ONNX-модели (NSFW, мат, спам, фишинг), без внешних сервисов
- **Экспорт данных** — все ваши пины, доски, комментарии одним JSON-файлом (152-ФЗ)
- **Темы** — светлая, тёмная, системная. Без мигания при переключении

---

## Скриншоты

|  |  |  |
|---|---|---|
| ![Лента](docs/screenshots/feed-light.png) | ![Пин](docs/screenshots/pin.png) | ![Доски](docs/screenshots/boards.png) |
| Лента | Страница пина | Доски |

|  |  |  |
|---|---|---|
| ![Поиск](docs/screenshots/search.png) | ![Тёмная тема](docs/screenshots/feed-dark.png) | ![Мобильная лента](docs/screenshots/feed-mobile.png) |
| Поиск | Тёмная тема | Лента на телефоне |

---

## Откуда контент

Openverse, Метрополитен, Кливленд, Wikimedia Commons, TheMealDB, xkcd, Wallhaven. Все работают из России без VPN и без ключей.

Запросы кэшируются на диск (`.cache/`) — один и тот же запрос уходит в API раз в сутки. Если источник лёг — лента падает на локальные моки, пустого экрана не будет.

`npm run warm` прогревает кэш заранее.

---

## Проверки и тесты

```bash
npm run typecheck
npm run lint
npm run test:api     # 369 pytest
npm run test:e2e     # 29 Playwright-сценариев
npm run ui:audit     # дизайн-система (нужен запущенный сервер)
npm run build
npm run index        # поисковый индекс
```

CI: frontend → backend → secrets → e2e (только после двух зелёных).

Минимум для любого изменения: `typecheck && lint && test:api && test:e2e`.

---

## Продакшн и Docker

```bash
docker build -t pinly --build-arg NEXT_PUBLIC_SITE_URL=https://pinly.example .
docker run -d -p 3000:3000 -v pinly-data:/app/.data \
  -e PINLY_JWT_SECRET="$(openssl rand -hex 32)" \
  -e PINLY_ENV=production \
  -e PINLY_BREVO_API_KEY="xkeysib-..." \
  -e PINLY_MAIL_FROM="no-reply@example.com" \
  -e PINLY_TRUST_PROXY=1 \
  pinly
```

`NEXT_PUBLIC_SITE_URL` — именно при **сборке** (`--build-arg`), не в `docker run -e`. Без него canonical и sitemap ведут на `localhost:3000`.

Бэкапить нужно `.data` — там база и файлы пользователей. `.cache` пересоздаётся.

---

## Документация

| Файл | О чём |
|---|---|
| [docs/architecture.md](docs/architecture.md) | два процесса на одном origin, слои, дерево проекта |
| [docs/privacy.md](docs/privacy.md) | что хранится, IP и e-mail в событиях, удаление аккаунта |
| [docs/seo-and-analytics.md](docs/seo-and-analytics.md) | категории, sitemap из БД, что видит краулер |
| [docs/embeddings.md](docs/embeddings.md) | векторный вкус, поиск по фото |
| [docs/performance.md](docs/performance.md) | что держит LCP/CLS |
| [docs/testing.md](docs/testing.md) | команды, CI, четыре ловушки |
| [DESIGN.md](DESIGN.md) | токены, шкалы, рецепты, анти-паттерны |

---

## Участие, лицензия, безопасность

MIT — берите, меняйте, используйте.

- **PR** — по [CONTRIBUTING.md](CONTRIBUTING.md): сначала issue, потом PR.
- **Уязвимости** — не открывайте публичный issue, порядок в [SECURITY.md](SECURITY.md).

Публичного демо нет — разворачивается двумя командами из «Быстрого старта».