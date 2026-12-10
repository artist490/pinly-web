# Фаза 6. Справочник контрактов

Карта API и типов, собранная по коду. Нужна, чтобы не выдумывать поля и не
гадать о путях. При расхождении с кодом **прав код**, а не этот файл.

---

## 6.1. Куда идёт запрос

```
приложение ──► https://<домен>/api/*  ──►  ┬─ Node (Next): /api/feed, /api/img, /api/search/image
                                          └─ Python (:8000): всё остальное, через rewrites
```

Правило маршрутизации (`next.config.ts:26`):

- `BACKEND_PREFIXES` — 15 префиксов уходят в Python целиком.
- `BACKEND_EXACT` — 5 точных путей.
- Плюс три рукописных: `/api/pin/:pid/comments`, `/api/pin/:pid/reactions`,
  `/api/pin/:pid/reactions/:kind`.
- **Всё, что не совпало** — либо роут Next, либо 404.

Приложение не должно знать об этом разделении: для него это один хост.

---

## 6.2. Python-эндпоинты (99)

### auth — 20

| Метод | Путь | Назначение |
|---|---|---|
| POST | `/api/auth/register` | Регистрация → `{ verificationRequired, email }` |
| POST | `/api/auth/verify-email` | Код из письма → `{ user, token }` |
| POST | `/api/auth/resend-code` | Повторное письмо |
| POST | `/api/auth/login` | Вход → `{ user, token }` |
| POST | `/api/auth/logout` | Выход |
| GET | `/api/auth/me` | Текущий пользователь или 401 |
| PATCH | `/api/auth/me` | Смена отображаемого имени |
| POST | `/api/auth/avatar` | Загрузка аватара (multipart, 204) |
| POST | `/api/auth/password/forgot` | Письмо со ссылкой |
| POST | `/api/auth/password/reset` | Сброс по токену |
| POST | `/api/auth/password` | Смена пароля (гасит все сессии) |
| DELETE | `/api/auth/account` | Удаление аккаунта (нужен пароль) |
| GET | `/api/auth/export` | Выгрузка данных JSON |
| POST | `/api/auth/qr/start` | Начало QR-входа — **не нужно приложению** |
| GET | `/api/auth/qr/{token}/image.svg` | — не нужно |
| GET | `/api/auth/qr/{token}/status` | — не нужно |
| GET | `/api/auth/qr/{token}/context` | — не нужно |
| POST | `/api/auth/qr/{token}/approve` | — не нужно |
| POST | `/api/auth/qr/{token}/claim` | — не нужно |
| GET | `/api/auth/dev/code` | Только dev/e2e |

> QR-вход — это **наоборот**: сайт показывает код, телефон подтверждает.
> Приложение может *подтверждать* чужие коды (сценарий «войти на сайте с
> телефона»), но это функция второй версии.

### boards — 8

| Метод | Путь |
|---|---|
| GET | `/api/boards` → `{ boards: Board[] }` |
| POST | `/api/boards` → `{ board }` |
| PATCH | `/api/boards/{id}` |
| DELETE | `/api/boards/{id}` |
| PUT | `/api/boards/{id}/pins/{pinId}` |
| DELETE | `/api/boards/{id}/pins/{pinId}` |
| PUT | `/api/boards/{id}/secret` |
| GET | `/api/boards/{id}/public` → `PublicBoard` |

### pins — 7

| Метод | Путь | Примечание |
|---|---|---|
| POST | `/api/pins` | multipart: `files[]`, `sizes` (JSON), `title`, `description`, `category`, `tags` |
| POST | `/api/pins/from-url` | JSON, snake_case |
| PATCH | `/api/pins/{id}` | |
| DELETE | `/api/pins/{id}` | |
| GET | `/api/uploads/{name}` | Отдача загруженного файла |
| GET | `/api/user-pins` | Свои пины |
| GET | `/api/saves-count` | Счётчики сохранений |

### social — 11

| Метод | Путь |
|---|---|
| GET | `/api/users/{id}` |
| GET | `/api/users/{id}/pins` |
| GET | `/api/users/{id}/boards` |
| POST | `/api/users/{id}/follow` |
| DELETE | `/api/users/{id}/follow` |
| GET | `/api/feed/subscriptions` |
| GET | `/api/pin/{id}/comments` |
| POST | `/api/pin/{id}/comments` |
| DELETE | `/api/comments/{id}` |
| PUT | `/api/comments/{id}/like` |
| DELETE | `/api/comments/{id}/like` |

### likes — 7

| Метод | Путь |
|---|---|
| GET | `/api/likes` → `{ likes: string[] }` |
| PUT | `/api/likes/{pinId}` |
| DELETE | `/api/likes/{pinId}` |
| GET | `/api/pin/{id}/reactions` |
| PUT | `/api/pin/{id}/reactions/{kind}` |
| DELETE | `/api/pin/{id}/reactions/{kind}` |
| GET | `/api/taste/pins` |

`kind` ∈ `"inspired" | "useful"`.

### groups — 13

| Метод | Путь |
|---|---|
| GET | `/api/groups` |
| GET | `/api/groups/mine` |
| GET | `/api/groups/postable` |
| POST | `/api/groups` |
| GET | `/api/groups/{id}` |
| PATCH | `/api/groups/{id}` |
| DELETE | `/api/groups/{id}` |
| POST | `/api/groups/{id}/join` |
| POST | `/api/groups/{id}/leave` |
| GET | `/api/groups/{id}/members` |
| POST | `/api/groups/{id}/members/{userId}/role` |
| PUT | `/api/groups/{id}/pins/{pinId}` |
| DELETE | `/api/groups/{id}/pins/{pinId}` |

### chats — 8

| Метод | Путь |
|---|---|
| GET | `/api/chats` → `ApiChat[]` |
| POST | `/api/chats` → начать чат |
| GET | `/api/chats/{id}` |
| GET | `/api/chats/{id}/messages?after=` |
| POST | `/api/chats/{id}/messages` |
| POST | `/api/chats/{id}/read` |
| GET | `/api/chats/unread` → число |
| DELETE | `/api/messages/{id}` |

### notifications — 5

| Метод | Путь |
|---|---|
| GET | `/api/notifications` |
| GET | `/api/notifications/count` |
| POST | `/api/notifications/read-all` |
| GET | `/api/notifications/prefs` |
| PUT | `/api/notifications/prefs` |

### media — 6

| Метод | Путь |
|---|---|
| POST | `/api/media` (multipart) |
| POST | `/api/media/url` |
| GET | `/api/media` |
| GET | `/api/media/external` |
| POST | `/api/media/external` |
| DELETE | `/api/media/{id}` |

### Остальные (не нужны приложению или нужны частично)

| Роутер | Пути | Нужно? |
|---|---|---|
| `feed.py` | `GET /api/pin/{id}` | Да — деталь загруженного пина |
| `tags.py` | `GET /api/tags/popular`, `GET /api/tags/{tag}/pins` | Да, если теги кликабельны |
| `moderation.py` | `POST /api/reports`, 2 admin | Только `reports` (жалоба) |
| `events.py` | 4 пути | Да — аналитика |
| `seo.py` | `GET /api/seo/urls` | Нет |
| `mealdb.py` | 2 пути | Нет (фото-поиск еды) |
| `img.py` | `GET /api/img/download` | Да — загрузка по URL |

---

## 6.3. Node-эндпоинты (3)

| Метод | Путь | Файл | Особенность |
|---|---|---|---|
| GET | `/api/feed?cursor&category&q` | `src/app/api/feed/route.ts` | Читает сессию из **cookie** — нужно добавить Bearer |
| GET | `/api/img?url=` | `src/app/api/img/route.ts` | Публичный, allowlist хостов, дисковый кэш |
| POST | `/api/search/image` | `src/app/api/search/image/route.ts` | multipart, определение типа по сигнатуре |

---

## 6.4. Типы

### Pin — `src/lib/pin.ts`

```typescript
type Pin = {
  id: string;              // префикс = источник: ov-, met-, cle-, wc-, meal-, wh-, xkcd-, up-
  title: string;
  description: string;
  category: string;
  tags: string[];
  author: string;
  width: number;
  height: number;
  seed: string;
  likes: number;
  sourceUrl?: string;      // оригинал или /api/uploads/…
  pageUrl?: string;        // страница источника (атрибуция)
  license?: string;        // "by-sa 2.0"
  provider?: string;       // "flickr"
  userId?: string;         // только up-
  authorAvatar?: string | null;
  saves?: number;
  slides?: PinSlide[];     // только up- с носителями
};

type PinSlide = {
  kind: "image" | "video";
  url: string;
  width?: number | null;
  height?: number | null;
  durationMs?: number;
  posterUrl?: string;
};
```

**Обязательно:** `pinImageSize(pin)` возвращает `[w, h]` с фолбэком
800×1200 — использовать для расчёта высоты карточки до загрузки картинки.

**Лицензии:** для внешних пинов `license`, `provider`, `pageUrl`
обязательны к показу — этого требуют Openverse и Wikimedia.

### FeedPage — `src/lib/feed-page.ts`

```typescript
type FeedPage = {
  pins: Pin[];
  nextCursor: number | null; // null = листать некуда
};
```

### Board — `src/lib/api/boards.ts`

```typescript
type Board = {
  id: string;
  title: string;
  createdAt: number;
  isSecret?: boolean;
  pinsCount?: number;
  pins: Pin[];        // срез, не все
};

type PublicBoard = Board & {
  isSecret: boolean;
  owner?: { id: string; name: string };
};
```

### Чат — `src/lib/api/chats.ts`

```typescript
type ChatParty = { id: string; displayName: string; avatarUrl: string | null };
type ApiChat = {
  id: string;
  member: ChatParty;
  lastMessage: LastMessage | null;
  unread: number;
  updatedAt: number;
};
type ApiChatMessage = {
  id: string;
  chatId: string;
  senderId: string;
  kind: "text" | "pin";
  // ... текст или пин
};
```

### Уведомления — `src/lib/api/notifications.ts`

Типы (`NotificationType`): `like`, `save`, `comment`, `reply`,
`comment_like`, `follow`, `inspired`, `useful`, `group_pin`, `group_poster`.

Словарь подписей — `src/app/settings/page.tsx:27` (`TYPE_LABELS`), перенести
как есть.

---

## 6.5. HTTP-слой — `src/lib/api/http.ts`

Перенести в приложение почти дословно. Что важно сохранить:

| Механизм | Зачем |
|---|---|
| `ApiError` с `status` и `serverMessage` | Экран выбирает текст по коду, а не по строке |
| `isStatus(err, 404)` | 404 = «нет», а не сбой |
| `onUnauthorized` | Сессия протухла → разлогинить и на вход |
| `queryString` | Пропускает `undefined` и пустые |
| Разбор `error` (Next) и `detail` (FastAPI) | Оба формата в проекте |
| Потолок длины `serverMessage` (300) | Чужой текст наружу не выпускаем |

Что меняется: абсолютный URL, заголовок `Authorization`, `requestMultipart`
(см. [01-backend-auth.md](01-backend-auth.md), 1.4).

---

## 6.6. Где что искать в исходниках

| Нужно | Файл |
|---|---|
| Типы пина | `src/lib/pin.ts` |
| Контракт ленты | `src/lib/feed-page.ts` |
| HTTP-клиент | `src/lib/api/http.ts` |
| Все API-вызовы | `src/lib/api/*.ts` (14 файлов) |
| Состояние сессии | `src/lib/state/session.tsx` |
| Состояние лайков | `src/lib/state/likes.tsx` |
| Доски (состояние) | `src/lib/state/boards.tsx` |
| Лента на сервере | `src/lib/server/feed.ts` |
| Прокси картинок | `src/lib/server/img-proxy.ts`, `src/app/api/img/route.ts` |
| Токены цвета | `src/app/globals.css` (`:root`, `[data-theme="dark"]`) |
| Иконки | `src/components/ui/Icons.tsx` |
| Навигация (низ) | `src/components/layout/BottomNav.tsx` |
| Правила маршрутизации | `next.config.ts` (`BACKEND_PREFIXES`, `BACKEND_EXACT`) |
| Сессия (Python) | `backend/deps.py`, `backend/session.py` |
| Эндпоинты | `backend/routers/*.py` (17 файлов) |

---

## 6.7. Чего в этом плане нет намеренно

- **Не описан `/admin`** — не переносится.
- **Не описаны SEO-страницы** — не переносятся.
- **Не описана схема SQLite** — приложение в неё не ходит, только через API.
- **Не описан деплой бэкенда** — не меняется (кроме правок фазы 1).
- **Не описаны тесты** — приложение тестируется руками на устройстве;
  автотесты (Detox/Maestro) — отдельная задача после релиза.

---

## 6.8. Проверка контрактов перед началом

Прежде чем писать первый экран, прогнать:

```bash
# 1. Бэкенд отвечает
curl -s https://<домен>/api/auth/me -o /dev/null -w "%{http_code}\n"   # 401 без токена

# 2. Bearer работает
curl -s https://<домен>/api/auth/me -H "Authorization: Bearer <token>"  # 200 + user

# 3. Лента отдаёт данные
curl -s "https://<домен>/api/feed?cursor=0" | head -c 200

# 4. Картинки проксируются
curl -s -o /dev/null -w "%{http_code} %{content_type}\n" \
  "https://<домен>/api/img?url=<разрешённый-url>"
```

Если хоть один пункт не проходит — вернуться к
[01-backend-auth.md](01-backend-auth.md), не начинать UI.
