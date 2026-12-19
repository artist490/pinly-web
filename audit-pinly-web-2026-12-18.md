# Аудит работоспособности Pinly — 18.12.2026

**Репозиторий:** `D:\мониторинг\pinly-web`, ветка `master`, HEAD `3177509` (feat(pins): «Сохранить по ссылке»).
**Шкала серьёзности:** S0 — критично (блокирует запуск/теряет данные), S1 — высоко (ломает сценарий, безопасность или приватность), S2 — средне (заметный функциональный дефект или обходное ограничение), S3 — низко (косметика/краевой случай).
**Авторы находок:** backend — субагент «Аудит-Бэкенд»; API/безопасность — «Аудит-API-Безопасность»; фронтенд — «Аудит-Фронтенд»; инфраструктура — «Аудит-Инфраструктура»; L1–L3 — руководитель.

## 1. Объём и допущения

Аудит кодовой базы в рабочей папке (Next.js 16 + FastAPI + SQLite), только чтение и запуск проверок; файлы проекта не изменялись. Проверено: бэкенд (`backend/**`), фронтенд (`src/**`), Next API/прокси и `next.config.ts`, сборка/конфиги/CI, свежий функционал «Сохранить по ссылке» (`backend/pagereader.py`, `backend/fetching.py`, `backend/pins.py`, UI-диалог).

**Ограничение получения результатов:** ответы трёх субагентов были прочитаны инструментом команды с обрезкой на 6000 знаках: по фронтенду доступны находки до F4 включительно, по API/безопасности — до SEC-6 (начало SEC-7 не попало), по инфраструктуре — до I4 (начало I5 не попало). Полный список backend (B1–B14) получен. В неполученной части перечисленных отчётов возможны дополнительные находки; в отчёт они не включены, чтобы не выдавать непрочитанное за проверенное.

## 2. Итоги проверок

| Проверка | Результат | Детали |
|---|---|---|
| `python -m pytest backend/tests -q` | **369 passed, 1 skipped** (370 собрано) | 669 warnings, 323 с (руководитель) / 146 с под `-n 4`; skip — видео-ветка без ffmpeg |
| `npm run build` | **OK**, exit 0 | Next.js 16.5.0 Turbopack, 45 страниц, 277,1 с |
| `npm run lint` | **OK**, exit 0 | без замечаний, 195,3 с |
| `npm run typecheck` | **OK**, exit 0 | `next typegen && tsc --noEmit`, 98,0 с |
| `npx eslint src --max-warnings=0` | **OK**, 0 ошибок/предупреждений | — |
| `npx tsc --noEmit` | **OK**, 0 ошибок | — |
| `npx playwright test --list` | 29 тестов, пропусков нет | сам прогон E2E не выполнялся |
| Docker CLI | в окружении отсутствует | находки I1, I4, начало I5 подтверждены статически |

Зелёные линт/типы/тесты не противоречат находкам: дефекты ниже — логические и контрактные, тестами не покрыты.

## 3. Сводка находок

**Всего: 31** — S0: 1; S1: 10; S2: 17; S3: 3.

| ID | Зона | Серьёзность | Кратко |
|---|---|---|---|
| I1 | Docker | S0 | Бэкенд не стартует под `USER node`: нет прав на `/app/.cache` |
| B1 | Бэкенд/права | S1 | Админка и сводка не проверяют отзыв сессии и бан |
| B2 | Бэкенд/файлы | S1 | Файл скрытого опубликованного пина отдаётся анонимно |
| SEC-1 | API/лимиты | S1 | `PINLY_TRUST_PROXY=0` включает доверие к XFF |
| SEC-2 | API/поиск по фото | S1 | Тело запроса буферизуется до проверки размера (DoS по RAM) |
| F1 | Фронтенд/настройки | S1 | Частичный сбой после смены пароля запирает в мёртвой сессии |
| I2 | CI | S1 | pytest в CI падает: нет `pytest-xdist` при `addopts = -n 4` |
| I3 | Next config | S1 | `/embed/*` не встраивается: общее правило перебивает `frame-ancestors *` |
| I4 | Docker/сборка | S1 | `NEXT_PUBLIC_SITE_URL` не передаётся при сборке образа |
| L1 | «Сохранить по ссылке» | S1 | `nopin` в стандартном виде `meta name="pinterest" content="nopin"` не распознаётся |
| L3 | «Сохранить по ссылке» | S1 | Разрешённый список хостов картинок (10 хостов) отклоняет большинство обычных сайтов |
| B3 | Бэкенд/152-ФЗ | S2 | Удаление аккаунта не удаляет файлы/векторы скрытых и отклонённых пинов без slides |
| B4 | Загрузка | S2 | Сиротские файлы при частичном сбое мультизагрузки |
| B5 | Валидация | S2 | `PATCH /api/pins` принимает неограниченные/неочищенные теги |
| B6 | Права/контракт | S2 | Владелец не видит свой скрытый опубликованный пин (404) |
| B7 | Фоновые задачи | S2 | При `PINLY_JOBS_DISABLED=1` новые пины навсегда `processing` |
| B8 | Аватар | S2 | Старый аватар удаляется до проверки нового |
| B9 | Поиск по группам | S2 | SQL-прелимит теряет старые совпадения |
| B10 | Комментарии | S2 | Комментарии к несуществующим/скрытым пинам создаются |
| B11 | Отзыв сессии | S2 | `/api/taste/pins` и реакции доверяют сырому JWT после logout/бана |
| SEC-3 | API/лимиты | S2 | Без прокси все пользователи в одной корзине `anon` (глобальный 429) |
| SEC-4 | API/search/image | S2 | Нет CORS/OPTIONS — веб-версия Expo не читает ответ |
| SEC-5 | `/api/img` | S2 | Неограниченный рост дискового кэша по уникальным URL |
| SEC-6 | CORS/кэш | S2 | `Vary: Origin` только в успешной ветке при `public, immutable` |
| F2 | Доски | S2 | Удаление активной доски оставляет `activeBoardId`; сохранение молча в никуда/404 |
| F3 | WB Chat | S2 | Первая ошибка залипает навсегда; опрос кода идёт после истечения |
| F4 | Чаты | S2 | При смене `chatId` остаются данные прошлого чата; `AbortController` не подключён |
| L2 | `fetching.py`/SSRF | S2 | IPv6-адрес не оборачивается в скобки — fetch падает/500 |
| B12 | Чаты | S3 | `find_pair_chat` принимает чат с третьим участником за личный |
| B13 | Чаты | S3 | Удаление последнего сообщения не обновляет `last_message_at` |
| B14 | Профиль | S3 | Публичный `pinsCount` считает скрытые/отклонённые пины |

---

## 4. Находки по зонам

### 4.1. Инфраструктура, сборка, Docker и CI

#### I1 — S0 — Docker: бэкенд не стартует под `USER node`
- **Симптом:** контейнер падает при импорте приложения с `PermissionError` при создании `/app/.cache`.
- **Доказательство:** `Dockerfile:48-50` — `chown -R node:node /app/.data /app/.next` (`.cache` не создан и не передан); `Dockerfile:63` — `USER node`; `.dockerignore:3` — `.cache` исключён из контекста; `backend/server.py:32` → `backend/embeddings.py:28` → `backend/cache.py:15-18` — `CACHE_DIR.mkdir(parents=True, exist_ok=True)` на импорте, путь по умолчанию `/app/.cache`.
- **Причина:** каталог кэша создаётся при импорте, прав под него в образе нет.
- **Исправление:** `ENV PINLY_CACHE_DIR=/app/.cache` либо `mkdir -p /app/.cache && chown -R node:node /app/.cache /app` перед `USER node`.
- **Проверка:** `docker build -t pinly . && docker run --rm -p 3000:3000 pinly`; в логах нет `PermissionError`, `/healthz` :8000 и `/` :3000 — 200.

#### I2 — S1 — CI backend: pytest падает из-за отсутствия `pytest-xdist`
- **Симптом:** шаг pytest в CI упадёт с `unrecognized arguments: -n`; локально скрыто, потому что xdist есть в глобальном Python.
- **Доказательство:** `pytest.ini:8` — `addopts = -n 4`; `backend/requirements-dev.txt:1-4` — только `-r requirements.txt` и `pytest>=9.0.3,<10`; `.github/workflows/ci.yml:49,52` — установка `requirements-dev.txt`, затем `python -m pytest backend/tests -q`.
- **Причина:** `pytest-xdist` не указан в зависимостях.
- **Исправление:** добавить `pytest-xdist>=3,<4` в `backend/requirements-dev.txt`.
- **Проверка:** в чистом venv `pip install -r backend/requirements-dev.txt && python -m pytest backend/tests -q` стартует с 4 воркерами.

#### I3 — S1 — `/embed/*` заблокирован для встраивания в продакшене
- **Симптом:** на `/embed/pin/pin-1` прод отдаёт `frame-ancestors 'none'` и `X-Frame-Options: DENY`; чужой сайт не может встроить iframe, хотя комментарий в конфиге обещает обратное.
- **Доказательство:** `next.config.ts:143-175` — правило `/embed/:path*` идёт до `/(.*)`; в Next заголовки применяются накопительно, побеждает последнее совпавшее правило (`node_modules/next/dist/server/lib/router-utils/resolve-routes.js:576-595`). Живой ответ `next start -p 3100` на `GET /embed/pin/pin-1`: `frame-ancestors 'none'`, `X-Frame-Options: DENY`.
- **Причина:** общее правило `/(.*)` перезаписывает embed-заголовки.
- **Исправление:** исключить `/embed` из общего правила (`source: "/((?!embed/).*)"`) или поставить embed-правило после `/(.*)`.
- **Проверка:** после сборки `curl -sI http://localhost:3000/embed/pin/pin-1` — `frame-ancestors *`, без `X-Frame-Options`; на `/` остаётся `DENY`.

#### I4 — S1 — Docker: `NEXT_PUBLIC_SITE_URL` не передаётся на этапе сборки
- **Симптом:** образ всегда получает `http://localhost:3000` в canonical/OG/sitemap; `-e NEXT_PUBLIC_SITE_URL=...` при `docker run` (как в README) не помогает, так как `NEXT_PUBLIC_*` инлайнится в бандл при сборке.
- **Доказательство:** `Dockerfile:30-32` — `COPY . .` → `RUN npm run build`, без `ARG`/`ENV NEXT_PUBLIC_SITE_URL` и `PINLY_REQUIRE_SITE_URL`; `src/lib/site.ts:4` — fallback `http://localhost:3000`; `README.md:316-325` — инструкция передаёт переменную только в `docker run`; `next.config.ts:18-23` — защита только при `PINLY_REQUIRE_SITE_URL=1`.
- **Исправление:** `ARG NEXT_PUBLIC_SITE_URL` + `ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL PINLY_REQUIRE_SITE_URL=1` перед сборкой; в README — `docker build --build-arg NEXT_PUBLIC_SITE_URL=...`.
- **Проверка:** собрать образ с другим доменом, `curl -s / | grep canonical` — домен из build-arg.

*Примечание:* оригинальный отчёт субагента по инфраструктуре обрезан на начале I5; дополнительные инфраструктурные находки не включены в отчёт.

### 4.2. Бэкенд FastAPI

#### B1 — S1 — Админка и сводка не проверяют отзыв сессии и бан
- **Симптом:** после `/api/auth/logout` или бана владельца старый JWT открывает `/api/admin/*` и `/api/ev/summary`, хотя `/api/auth/me` уже 401.
- **Доказательство:** `backend/deps.py:120-151` — `require_owner`/`require_admin` не вызывают `session_revoked` и не проверяют `is_blocked`; `backend/events.py:124`. Воспроизведено субагентом: logout → `GET /api/admin/overview` со старым cookie/Bearer = 200; `is_blocked=1` → 200; `me` = 401.
- **Причина:** проверка только email/email_verified в обход `current_user`.
- **Исправление:** проверять `session_revoked(payload,row)`, `row["is_blocked"]`, `email_verified` в `require_owner`/`require_admin`.
- **Проверка:** тест logout/бан → 401/403 на `/api/admin/overview` и `/api/ev/summary`.

#### B2 — S1 — Файл скрытого опубликованного пина отдаётся анонимно
- **Симптом:** при `status='published'`, `is_hidden=1`: `/api/pin/{id}` → 404, но `GET /api/uploads/<file>` анонимно → 200.
- **Доказательство:** `backend/routers/pins.py:228-232` — гейт смотрит только `status != 'published'`, `is_hidden` игнорируется. Воспроизведено: uploads 200, pin 404.
- **Исправление:** считать файл скрытым при `status != 'published'` ИЛИ `is_hidden=1`; отдавать только владельцу/админу.
- **Проверка:** скрыть пин → анонимный `/api/uploads/<file>` = 404, владелец/админ = 200.

#### B3 — S2 — Удаление аккаунта не удаляет файлы/векторы скрытых и отклонённых пинов без slides
- **Симптом (152-ФЗ):** при удалении аккаунта cover-файлы legacy-пинов без `pin_slides` и векторы скрытых/отклонённых пинов остаются.
- **Доказательство:** `backend/erasure.py:46` — `rows = pins.pins_of_user(...)`, `:72-73`; `backend/pins.py:290-301` — `pins_of_user` всегда с `visible_clause` (`status='published' and is_hidden=0`); слайды маскируют дефект только для новых загрузок (`backend/slides.py:98-110`).
- **Исправление:** отдельная выборка всех пинов пользователя без `visible_clause` для `forget_files`/`forget_vectors`.
- **Проверка:** тест с rejected/hidden пином без slides и вектором → файл и вектор удалены.

#### B4 — S2 — Сиротские файлы при частичном сбое мультизагрузки
- **Симптом:** `POST /api/pins` с `files=[валидный, битый]`: первый уже записан на диск, второй отклонён → 400, первый файл навсегда в uploads.
- **Доказательство:** `backend/routers/pins.py:100-113` — `names = [await uploads.save_upload(item) for item in chosen]` вне try; очистка только внутри `create_media`.
- **Исправление:** сохранять в цикле и удалять уже сохранённые файлы при любом исключении.
- **Проверка:** тест с битым вторым файлом → каталог uploads не изменился.

#### B5 — S2 — `PATCH /api/pins` принимает неограниченные/неочищенные теги
- **Симптом:** `tags=["#tag", "x"*100000]` сохраняется как есть (`#` не снят, 100000 символов), в отличие от `create_media` → `clean_tags`.
- **Доказательство:** `backend/pins.py:564-566` — `body.tags[:8]` без `strip`/`lstrip('#')` и лимита; `clean_tags` только в `create_media` (`backend/pins.py:341-343`). Воспроизведено: PATCH 200, `tag_len=100000`.
- **Исправление:** общая нормализация тегов в `update`/схеме.
- **Проверка:** PATCH с `#` и длинным тегом → очищенные/обрезанные значения или 400.

#### B6 — S2 — Владелец не видит свой скрытый опубликованный пин
- **Симптом:** `status='published'`, `is_hidden=1`: `GET /api/pin/{id}` автору → 404 (и анониму 404).
- **Доказательство:** `backend/pins.py:198-204` — ветка владельца только при `status_of(row) != "published"`.
- **Исправление:** возвращать карточку владельцу при невидимости публично (`status != published` или `is_hidden`).
- **Проверка:** тест — скрытый published: owner 200, аноним 404.

#### B7 — S2 — При `PINLY_JOBS_DISABLED=1` новые пины навсегда `processing`
- **Симптом:** `jobs.enqueue` возвращает None, но роутеры уже перевели пин в `processing`; `POST /api/pins` → 200 `status:"processing"`, пин невидим навсегда.
- **Доказательство:** `backend/jobs.py:51-54,101-109`; `backend/routers/pins.py:117-119,155-157,280-282`; `backend/pins.py:395-412`. Воспроизведено: `PINLY_JOBS_DISABLED=1` + `INLINE=0` → `pin_status="processing"`.
- **Исправление:** при отключённых джобах выполнять `process_pin` синхронно (как inline) либо не переводить в processing при `enqueue()==None`.
- **Проверка:** тест с `PINLY_JOBS_DISABLED=1` — пин публикуется.

#### B8 — S2 — Старый аватар удаляется до проверки нового
- **Симптом:** `POST /api/auth/avatar` с файлом, прошедшим сигнатуру, но не открывающимся Pillow → 400, а старый файл уже удалён; `avatar_url` ведёт на удалённый файл.
- **Доказательство:** `backend/accounts.py:256-262` — discard старого до `imageops.normalize`. Воспроизведено: первый аватар 200, второй битый 400, `old_file_exists=false`.
- **Исправление:** сначала normalize+write нового, затем обновление БД, потом discard старого.
- **Проверка:** валидный → битый: старый файл остаётся.

#### B9 — S2 — Поиск по группам теряет старые совпадения из-за SQL-прелимита
- **Симптом:** `GET /api/groups?q=...` ищет подстроку только среди последних `limit*5` групп; совпадение в более старой группе не возвращается никогда.
- **Доказательство:** `backend/groups.py:161-174` — SQL `order by created_at desc limit ?`, затем Python-фильтр по `q`. Воспроизведено: 6 групп, искомая — самая старая, `?q=needle&limit=1` → 0.
- **Исправление:** при непустом `q` не ограничивать выборку до фильтрации (или искать в SQL и пагинировать).
- **Проверка:** тест с >5 группами, совпадение в самой старой находится при любом limit.

#### B10 — S2 — Комментарии к несуществующим/скрытым пинам создаются
- **Симптом:** `POST /api/pin/up-doesnotexist/comments` → 200 и строка в comments; аналогично для скрытых/неопубликованных.
- **Доказательство:** `backend/social.py:217-245` — `add_comment` проверяет текст и parent_id, но не существование и видимость пина; `backend/routers/social.py:61-74`. Воспроизведено: 200 `{"ok":true}`.
- **Исправление:** проверять существование и публичную видимость пина перед вставкой (404), `list_comments` тоже фильтровать.
- **Проверка:** тест — комментарий чужим к несуществующему/скрытому пину → 404.

#### B11 — S2 — `/api/taste/pins` и реакции доверяют сырому JWT после logout/бана
- **Симптом:** после logout (`session_version+1`) старый Bearer продолжает получать `userId/likeIds/saveIds` в `GET /api/taste/pins`; реакции возвращают `mine` для отозванного/забаненного.
- **Доказательство:** `backend/routers/likes.py:55-57` (`reactions_get: session_payload` без проверок), `:93-100` (`taste_pins`: только `session_payload` и `"sub"`). Воспроизведено: лайк → logout → старый Bearer → 200 с телом.
- **Исправление:** `optional_user` или проверка `user_by_id` + `session_revoked` + `is_blocked` + `email_verified`.
- **Проверка:** тест — после logout/бана старый Bearer → `userId=null`/401, `reactions mine=[]`.

#### B12 — S3 — `find_pair_chat` принимает чат с третьим участником за личный
- **Симптом:** чат a,b,c; `start_chat(a,b)` находит его как личный; переписка a,b видна c.
- **Доказательство:** `backend/chats.py:142-151` — `where cm.user_id in (?,?) group by chat_id having count(*)=2 ...`: строки третьего отсекаются WHERE. Воспроизведено: `find_pair_chat(a,b)` вернул `chat-triple`.
- **Исправление:** проверять общее число участников подзапросом (или `NOT EXISTS` третьего).
- **Проверка:** тест с 3 участниками → `find_pair_chat(a,b)=None`, создаётся новый чат.

#### B13 — S3 — Удаление последнего сообщения не обновляет `last_message_at`
- **Симптом:** `DELETE /api/messages/{id}` удаляет строку, но `chats.last_message_at` остаётся временем удалённого; список чатов показывает старый updatedAt/сортировку.
- **Доказательство:** `backend/chats.py:316-323`, `:136,192`.
- **Исправление:** после delete пересчитать `max(created_at)` по messages чата и обновить `last_message_at`/NULL.
- **Проверка:** тест — два сообщения, удалить последнее → время предыдущего.

#### B14 — S3 — Публичный `pinsCount` считает скрытые/отклонённые/обрабатываемые пины
- **Симптом:** `GET /api/users/{id}` отдаёт `pinsCount` по всем строкам pins, а `/pins` — только published.
- **Доказательство:** `backend/social.py:39-47` — `count(*) from pins where user_id = ?` без `visible_clause`. Воспроизведено: rejected пин → `pinsCount=1`.
- **Исправление:** считать только `published` и не hidden.
- **Проверка:** тест — rejected/hidden пин не увеличивает публичный `pinsCount`.

*Кандидаты без отдельного сценария (из отчёта субагента):* `seo.urls(kind='all', limit=5000)` может вернуть до 6×5000 URL при `MAX_URLS=5000` (`backend/seo.py:91-99`); `/api/pins/from-url` при выключенных jobs тоже оставляет пин в `processing` (корень B7); `admin.system_info` считает `cacheBytes` по `WEB_ROOT/.cache` вместо `CACHE_DIR` (`backend/admin.py:701`).

### 4.3. Next API и безопасность

#### SEC-1 — S1 — `PINLY_TRUST_PROXY` проверяется на истинность строки
- **Симптом:** при `PINLY_TRUST_PROXY=0`/`false` включается доверие к клиентскому `X-Forwarded-For` — лимит 20/мин обходится подменой заголовка.
- **Доказательство:** `src/app/api/search/image/route.ts:31-37` — `if (process.env.PINLY_TRUST_PROXY)`.
- **Исправление:** сравнивать с `"1"`.
- **Проверка:** юнит-тест `bucket()` с env `"0"`, `"1"`, отсутствующим; при `"0"` ключ всегда `anon`.

#### SEC-2 — S1 — Тело запроса буферизуется целиком до проверки размера
- **Симптом:** `req.formData()` читает весь multipart в память, и только потом проверяется `file.size > MAX_PHOTO_BYTES` (DoS по RAM).
- **Доказательство:** `src/app/api/search/image/route.ts:63-76` — `await req.formData()` (65) до проверки (74).
- **Исправление:** ограничивать `Content-Length`/поток до `formData()`, обрывать на `MAX_PHOTO_BYTES + запас`.
- **Проверка:** запрос с `Content-Length > MAX_PHOTO_BYTES*2` → 413 без чтения тела.

#### SEC-3 — S2 — Без прокси все пользователи в одной корзине `anon`
- **Симптом:** любой клиент 20 запросами за минуту блокирует поиск по фото для всех (429).
- **Доказательство:** `src/app/api/search/image/route.ts:31-36`, `:23`.
- **Исправление:** per-connection IP платформы или общий лимитер в SQLite, как в `backend/ratelimit.py`.
- **Проверка:** два клиента за прокси не влияют друг на друга; без XFF лимит не блокирует всех.

#### SEC-4 — S2 — Нет CORS/OPTIONS на `/api/search/image`
- **Симптом:** с origin `http://localhost:8081` POST проходит, но ответ блокируется браузером; `/api/feed`, `/api/img`, `/api/pin-detail` CORS отдают.
- **Доказательство:** `src/app/api/search/image/route.ts` не использует `corsHeaders` и не экспортирует `OPTIONS`; сравнить с `src/app/api/feed/route.ts:12-17`.
- **Исправление:** добавить `OPTIONS` и `corsHeaders(origin)` во все ответы `POST`.
- **Проверка:** `OPTIONS` с Origin → 204 + ACAO; POST с тем же Origin содержит ACAO.

#### SEC-5 — S2 — Неограниченный рост дискового кэша `/api/img`
- **Симптом:** любой может наполнить `.cache/img` уникальными URL разрешённых хостов; нет лимита по IP, in-flight дедупликации; sweep удаляет только старше 30 дней.
- **Доказательство:** `src/app/api/img/route.ts:16,62-71,73-91`; комментарий об отсутствии IP-лимита `:4-8`.
- **Исправление:** квота/LRU по байтам, rate limit, дедупликация одновременных загрузок, TTL.
- **Проверка:** нагрузочный тест с уникальными URL → размер каталога ограничен квотой; отказ при превышении.

#### SEC-6 — S2 — `Vary: Origin` только в успешной ветке при `public, immutable`
- **Симптом:** ответ для запрещённого Origin кэшируется без `Vary: Origin` и может быть отдан разрешённому Origin без ACAO.
- **Доказательство:** `src/lib/server/cors.ts:30-39` — `Vary` внутри успешной ветки; `src/app/api/img/route.ts:19-22,127`.
- **Исправление:** всегда возвращать `Vary: Origin` в `corsHeaders`, даже при пустом ответе.
- **Проверка:** чужой Origin → `Vary: Origin` есть; разрешённый → ACAO присутствует.

*Примечание:* отчёт субагента обрезан на начале SEC-7 (`/api/feed` и …); дальнейшие находки не включены.

### 4.4. Фронтенд

#### F1 — S1 — Частичный сбой после смены пароля запирает в «сломанной» сессии
- **Симптом:** после смены пароля, если автовход с новым паролем не удался, UI показывает «Сервер недоступен», остаётся на `/settings` с «живым» пользователем в контексте, но все запросы идут с погашенной кукой (401); повторная отправка со старым паролем отвечает «Старый пароль неверный».
- **Доказательство:** `src/components/profile/PasswordForm.tsx:32-58` — `apiChangePassword` и `apiLogin` в одном `try`; при ошибке `apiLogin` вызывается `fail(...)`, `refreshUser`/`signOut` не вызываются; `backend/routers/auth.py:371-383` — сервер гасит сессию сразу после смены пароля.
- **Исправление:** после `apiChangePassword` считать пароль изменённым отдельно; в любом случае `refreshUser()`/локальный выход; для ошибки `apiLogin` — «Пароль изменён — войдите заново с новым паролем».
- **Проверка:** имитировать 500/обрыв на `POST /api/auth/login` после успешного `POST /api/auth/password`; UI сообщает об успешной смене, сессия/шапка анонимна.

#### F2 — S2 — Удаление активной доски оставляет мёртвый `activeBoardId`
- **Симптом:** после удаления активной доски «Сохранить» на карточках пытается сохранить в удалённую доску: в локальном режиме ложный тост, в БД — «Пин не сохранился в доску.» (404).
- **Доказательство:** `src/lib/state/boards.tsx:202-210` — `deleteBoard` фильтрует `boards`, но не трогает `activeBoardId`; `src/components/pin/SaveControls.tsx:53-72` — `quickSave` использует `activeBoardId` как есть; `src/components/board/BoardView.tsx:279-284`.
- **Исправление:** в `deleteBoard` при совпадении с `activeBoardId` переключать на следующую доску или `null`; в `quickSave` проверять существование доски.
- **Проверка:** unit-тест `BoardsProvider` и e2e: удалить активную доску → сохранить пин → тост не врёт, пин в существующей/новой доске.

#### F3 — S2 — WB Chat: первая ошибка залипает навсегда, опрос кода идёт после истечения
- **Симптом:** при кратковременной недоступности `GET /api/wbchat/status` секция навсегда показывает «Настройки WB Chat недоступны» без повтора; опрос каждые 4 с продолжается и после `code.expiresAt`.
- **Доказательство:** `src/components/settings/WbChatSettings.tsx:34-44` (`failed` без сброса), `:46-61` (нет повторной загрузки), `:64-75` (интервал не учитывает `expiresAt`, нет `document.hidden`); `src/lib/api/wbchat.ts:16-20`.
- **Исправление:** кнопка «Повторить»/автоповтор с backoff; остановка опроса по `Date.now() >= code.expiresAt`; не опрашивать в скрытой вкладке.
- **Проверка:** e2e с 503 на первом запросе (кнопка возвращает секцию) и с `expiresAt` в прошлом (опрос прекращается, «код истёк»).

#### F4 — S2 — Чат: при смене `chatId` остаются данные прошлого чата
- **Симптом:** при переходе `/messages/A` → `/messages/B` до ответа сервера видны заголовок и сообщения A, а поле ввода уже позволяет отправлять в B; запросы первого эффекта не отменяются, хотя `AbortController` создаётся.
- **Доказательство:** `src/components/chat/useChatThread.ts:30-36` (`chat`, `messages` без привязки к `chatId`), `:64-90` (`controller` на 68, но `apiChat`/`apiChatMessages` на 70-71 без `signal`); `src/components/chat/ChatView.tsx:19-33` — нет `key={chatId}`.
- **Исправление:** передать `controller.signal`; сбрасывать `chat`/`messages`/`error` при смене `chatId` или монтировать `ChatView` с `key={chatId}`.
- **Проверка:** e2e-переход A→B с задержкой ответа: до ответа не видно чужих данных, старые запросы отменены.

*Примечание:* оригинальный отчёт субагента обрезан на середине F4; последующие находки фронтенда не включены.

### 4.5. «Сохранить по ссылке» и SSRF-слой (находки руководителя, проверены воспроизведением)

#### L1 — S1 — `nopin` в стандартном формате не распознаётся
- **Симптом:** страницы с `meta name="pinterest" content="nopin"` (стандартный способ запретить сохранение изображений) не отклоняются: `parse_page_html` возвращает `nopin: false`, и пин сохраняется.
- **Доказательство:** `backend/pagereader.py:245` — `nopin = "nopin" in parser.meta`, проверяются **ключи** метатегов; метатег `name="pinterest" content="nopin"` кладёт ключ `pinterest`, значение `nopin`. Проверка скриптом: HTML с `name="pinterest" content="nopin"` → `nopin=False`; с `name="nopin"` → `True`. Тесты `backend/tests/test_pagereader.py` покрывают только `name="nopin"`.
- **Причина:** неверная семантика проверки nopin.
- **Исправление:** считать `nopin` при `parser.meta.get("pinterest") == "nopin"` (и сохранить поддержку `name="nopin"`), добавить тест на стандартный формат.
- **Проверка:** `parse_page_html` для `name="pinterest" content="nopin"` → `nopin=True`, `read_page` → 422 `"nopin"`.

#### L2 — S2 — IPv6-адрес не оборачивается в скобки при pinning
- **Симптом:** для домена, резолвящегося в глобальный IPv6-адрес, `fetch_capped_response` строит `pinned = f"https://{ip}{parts.path}"` без `[ ]`; URL невалиден (`urlsplit("https://2606:4700::6810:84e5/x")` → `hostname="2606"`, `port` падает `ValueError`), запрос падает/дает 500 вместо чтения страницы.
- **Доказательство:** `backend/fetching.py:58-75` (IPv6-адрес принимается, host в `netloc` оборачивается в скобки), `:109` (`pinned = f"https://{ip}{parts.path}"` без скобок). Проверено скриптом.
- **Исправление:** `ip_host = f"[{ip}]" if ":" in ip else ip`; использовать `f"https://{ip_host}{parts.path}"`.
- **Проверка:** unit-тест `fetch_capped_response` при `resolve` → IPv6-адрес: собранный URL содержит `[адрес]`; запрос к странице с AAAA-only хостом проходит.

#### L3 — S1 — Разрешённый список хостов картинок отклоняет большинство страниц
- **Симптом:** «Сохранить по ссылке» работает только для страниц, чей `og:image` лежит на 10 хостах из `ALLOWED_IMG_HOSTS` (Wikimedia, Flickr, музейные CDN, themealdb, i.ibb.co). Для обычных сайтов (CDN Unsplash, Pinterest, магазины, блоги и т.п.) `read_page` → 400 `"image host not allowed"`, то есть основная продуктовая фича не срабатывает на большинстве ссылок, хотя UI обещает «сервер сам найдёт картинку».
- **Доказательство:** `backend/pagereader.py:376-377` — `if not images.is_allowed_img_host(image_host): raise HTTPException(400, "image host not allowed")`; `backend/images.py:60-71` — список из 10 хостов; `src/components/pin/SaveFromUrlDialog.tsx:107-108` — обещание пользователю.
- **Причина:** allowlist, рассчитанный на прокси публичной ленты, переиспользован как условие для произвольных пользовательских ссылок.
- **Исправление:** для from-url разрешать любой публичный https-хост картинки, проверяя его через `fetching.resolve` (уже есть SSRF-проверка и лимит байт) и раздавая скачанную картинку с нашего диска/через `/api/img`; либо явно ограничить фичу whitelist-ом в UI и документации. Вариант с allowlist расширить не решает проблему произвольных сайтов.
- **Проверка:** e2e/интеграционный тест: страница на тестовом внешнем хосте с `og:image` на обычном CDN → пин создан; приватный/локальный адрес картинки по-прежнему отклоняется.

---

## 5. Порядок закрытия

1. **Сначала P0/P1 (блокеры и безопасность):**
   1. `I1` — Dockerfile: права на `.cache` (без этого Docker-запуск не работает).
   2. `B1`, `B2`, `B11` — единый гейт прав: `session_revoked`/`is_blocked`/`email_verified` в админке, `/api/taste/pins`, реакциях; `is_hidden` в раздаче `/api/uploads`.
   3. `SEC-1`, `SEC-2` — `PINLY_TRUST_PROXY === "1"`; лимит тела до `formData()`.
   4. `L1`, `L3` — nopin по стандарту и политика хостов для from-url (иначе фича либо не работает, либо нарушает запрет источника).
   5. `I2`, `I3`, `I4` — `pytest-xdist` в dev-зависимости; порядок CSP-правил для `/embed`; `ARG/ENV` для `NEXT_PUBLIC_SITE_URL` в Dockerfile + README.
   6. `F1` — корректная обработка частичного сбоя при смене пароля.
2. **Затем P2 (функциональные дефекты):** `B3`–`B10`, `SEC-3`–`SEC-6`, `F2`–`F4`, `L2`.
3. **Затем P3 (краевые):** `B12`–`B14` и кандидаты из отчёта бэкенда (`seo.urls`, `from-url` при выключенных jobs, `admin.system_info`).
4. Для каждой правки — тест, воспроизводящий дефект (список проверок выше), и повторный полный прогон: `python -m pytest backend/tests -q`, `npm run lint`, `npm run typecheck`, `npm run build`; перед миграциями/изменением Docker — резервная копия `.data` и прогон на копии.

## 6. Что не проверялось и открытые вопросы

- Сам прогон E2E Playwright не выполнялся (только `--list`: 29 сценариев); `ui:audit`, `seo:report`, `perf:report`, `probe:embeddings` не запускались.
- Docker CLI в окружении отсутствует: I1, I4 и начало I5 подтверждены статически; живой `docker run` не проверялся.
- Живой боевой сервер/прод-база, внешние API (Openverse, музеи, эмбеддинги, почта, WB Chat) не проверялись; поведение подтверждено кодом/локальными тестами.
- Отчёты субагентов по фронтенду (после F4), API/безопасности (после SEC-6) и инфраструктуре (после I4) обрезаны инструментом чтения; остаток этих списков не получен и в отчёт не включён.
- Найденные дефекты не исправлялись: запрос был на аудит и отчёт.

## 7. Приложение: как проводился аудит

- **Аудит-Бэкенд** — `backend/**`, `python -m pytest backend/tests -q`; воспроизведение B1–B14 отдельными скриптами во временном каталоге.
- **Аудит-Фронтенд** — `src/app/**`, `src/components/**`, `src/lib/**`; `npx eslint src --max-warnings=0`, `npx tsc --noEmit`.
- **Аудит-API-Безопасность** — `src/app/api/**`, `next.config.ts`, `src/lib/server/**`, `pagereader/fetching`, CORS/лимиты/кэш.
- **Аудит-Инфраструктура** — `npm run build/lint/typecheck`, Playwright `--list`, Dockerfile, `.github/workflows`, конфиги; живой `next start -p 3100` для проверки заголовков `/embed`.
- **Руководитель** — проверка воспроизведением L1–L3, сверка ключевых находок с кодом, сведение и нумерация, этот отчёт (`audit-pinly-web-2026-12-18.md`).

## 8. Статус исправлений (18.12.2026, после аудита)

Все 31 находка исправлены силами пяти агентов и руководителя; изменения лежат в рабочем дереве без коммита.

| ID | Статус | Что изменено |
|---|---|---|
| I1 | исправлено | `Dockerfile`: `PINLY_CACHE_DIR=/app/.cache`, `mkdir -p` и `chown` для `.cache` до `USER node` |
| I2 | исправлено | `backend/requirements-dev.txt`: добавлен `pytest-xdist>=3,<4` |
| I3 | исправлено | `next.config.ts`: общее правило заголовков исключает `/embed` (`/((?!embed(?:/|$)).*)`) |
| I4 | исправлено | `Dockerfile`: `ARG/ENV NEXT_PUBLIC_SITE_URL` (и `PINLY_REQUIRE_SITE_URL`) до `npm run build`; `README.md` обновлён на `docker build --build-arg` |
| B1 | исправлено | `backend/deps.py`: `require_owner`/`require_admin` проверяют запись пользователя, `session_revoked`, `is_blocked`, `email_verified` |
| B2 | исправлено | `backend/routers/pins.py`: `/api/uploads/*` скрыт при `status != 'published'` ИЛИ `is_hidden`; доступ владельцу/админу |
| B3 | исправлено | `backend/erasure.py`: удаление аккаунта собирает все пины через `pins_of_user_any` (включая скрытые/отклонённые) |
| B4 | исправлено | `backend/routers/pins.py`: при частичном сбое мультизагрузки сохранённые файлы удаляются |
| B5 | исправлено | `backend/pins.py`: единый `clean_tags` (список/строка, `#`, лимит 40 символов, до 8 тегов) в `update` и `create_from_url` |
| B6 | исправлено | `backend/pins.py`: владелец видит свой скрытый опубликованный пин; аноним — 404 |
| B7 | исправлено | `backend/jobs.py`: при `PINLY_JOBS_DISABLED=1` `process_pin` выполняется синхронно, пины не зависают в `processing` |
| B8 | исправлено | `backend/accounts.py`: новый аватар сначала нормализуется и пишется, старый удаляется только после успеха |
| B9 | исправлено | `backend/groups.py`: при непустом `q` поиск идёт по всем группам, без SQL-прелимита `limit*5` |
| B10 | исправлено | `backend/social.py`: проверка существования и видимости пина для комментариев (404), фильтрация `list_comments` |
| B11 | исправлено | `backend/routers/likes.py`: `reactions_get` и `taste_pins` используют `optional_user` (отозванный/забаненный токен не даёт пользователя) |
| B12 | исправлено | `backend/chats.py`: `find_pair_chat` проверяет общее число участников чата (не считает чат a,b,c личным) |
| B13 | исправлено | `backend/chats.py`: `delete_message` пересчитывает `last_message_at` по оставшимся сообщениям |
| B14 | исправлено | `backend/social.py`: публичный `pinsCount` считается через `visible_clause` |
| SEC-1 | исправлено | `src/app/api/search/image/route.ts`: доверие XFF только при `PINLY_TRUST_PROXY === "1"` |
| SEC-2 | исправлено | `src/app/api/search/image/route.ts`: проверка `Content-Length` и потоковое чтение тела с лимитом до разбора `FormData` |
| SEC-3 | исправлено | `src/app/api/search/image/route.ts`: при отсутствии доверенного прокси — отдельная мягкая общая корзина (200/мин), per-IP лимит только через доверенный прокси |
| SEC-4 | исправлено | `src/app/api/search/image/route.ts`: добавлены `OPTIONS` и CORS-заголовки во все ответы |
| SEC-5 | исправлено | `src/app/api/img/route.ts`: квота кэша (256 МБ / 5000 файлов), LRU-очистка, in-flight дедупликация, бюджет новых скачиваний |
| SEC-6 | исправлено | `src/lib/server/cors.ts`: `Vary: Origin` возвращается всегда, включая чужой/пустой Origin |
| F1 | исправлено | `src/components/profile/PasswordForm.tsx`: раздельные обработки смены пароля и автовхода, `signOut` и понятное сообщение при сбое автовхода |
| F2 | исправлено | `src/lib/state/boards.tsx`, `src/components/pin/SaveControls.tsx`: переключение `activeBoardId` при удалении активной доски и проверка существования доски в `quickSave` |
| F3 | исправлено | `src/components/settings/WbChatSettings.tsx`: кнопка «Повторить», сброс ошибки, остановка опроса по `expiresAt`, учёт `document.hidden`, UI истёкшего кода |
| F4 | исправлено | `src/components/chat/ChatView.tsx`, `src/components/chat/useChatThread.ts`: `key={chatId}` для перемонтирования, передача `AbortSignal` в запросы и поллинг |
| L1 | исправлено | `backend/pagereader.py`: `nopin` распознаётся и как `meta name="pinterest" content="nopin"`, и как `meta name="nopin"` |
| L2 | исправлено | `backend/fetching.py`: IPv6-адрес в pinning оборачивается в `[ ]` |
| L3 | исправлено | `backend/pagereader.py`, `backend/pins.py`, `backend/uploads.py`: картинка скачивается через SSRF-безопасный `fetching` с любого публичного https-хоста, нормализуется и хранится локально в uploads (`uploads.store_image`); атрибуция `pageUrl`/`license` сохраняется, legacy allowlist оставлен только для старого `source_url` |

**Тесты:** добавлены `backend/tests/test_audit_fixes_a.py` (15 тестов: B1–B8, B11, L1–L3) и `backend/tests/test_audit_fixes_b.py` (5 тестов: B9, B10, B12–B14). Устаревший `backend/tests/test_pagereader.py::test_read_page_rejects_image_host_outside_allowlist` заменён на `test_read_page_allows_image_host_outside_old_allowlist` под новое поведение L3.

**Итоговый прогон после исправлений:**
- `python -m pytest backend/tests -q -n 4` — **389 passed, 1 skipped** (727 warnings, 127.9 с).
- `npx eslint src --max-warnings=0` — **OK**, без замечаний.
- `npx tsc --noEmit` — **OK**, 0 ошибок.
- `npm run build` — **OK**, прод-сборка создана (`.next/BUILD_ID` присутствует).
- Docker CLI в окружении отсутствует: I1/I4 подтверждены статически и тестами не покрываются (живой `docker build/run` не выполнялся).
- E2E Playwright и ручная проверка в браузере не запускались.

**Открытые замечания:** часть отчётов субагентов-аудиторов была обрезана на 6000 знаках (см. раздел 1), поэтому находки из неполученной части в этот список не входят. Изменения не закоммичены.
