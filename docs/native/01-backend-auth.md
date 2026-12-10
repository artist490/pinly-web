# Фаза 1. Подготовка бэкенда (исторический план)

> Bearer-аутентификация и API-контракты для нативного приложения уже
> реализованы и используются клиентом. Этот файл описывает исходные шаги и
> служит историей решений; текущее состояние экранов и выпуска — в
> [04-screens.md](04-screens.md) и [05-release.md](05-release.md).

Пока эти три шага не сделаны, приложение не сможет ни войти, ни загрузить
ленту. Фаза небольшая по объёму, но обязательная и первая.

Ничего из этого не ломает веб: cookie-путь остаётся рабочим, Bearer
добавляется рядом.

---

## 1.1. Bearer-токен в Python-бэкенде

### Проблема

`backend/deps.py:29` читает токен только из cookie:

```python
token = request.cookies.get(SESSION_COOKIE, "")
```

React Native не хранит httpOnly cookie автоматически, а `SameSite=lax` не
пропускает кросс-доменные запросы. Приложение должно присылать токен в
заголовке `Authorization: Bearer <token>`.

### Решение

Правка ровно в одном месте — `session_payload` в `backend/deps.py`. Через неё
ходят все 99 эндпоинтов (`current_user` вызывает её первой строкой), поэтому
менять 99 мест не нужно.

```python
def session_payload(request: Request) -> dict | None:
    """Разобрать токен сессии: подпись и срок действия проверены, пользователя
    в базе может уже и не быть.

    Два транспорта, один токен: cookie для сайта (httpOnly, SameSite=lax) и
    Authorization: Bearer для нативного приложения, у которого cookie-хранилища
    нет. Порядок — сначала заголовок: приложение не должно зависеть от того,
    не прилипла ли к запросу чужая кука.
    """
    token = bearer_token(request) or request.cookies.get(SESSION_COOKIE, "")
    return jwt_decode(token) if token else None


def bearer_token(request: Request) -> str:
    """Токен из заголовка Authorization, если он там есть и он Bearer."""
    header = request.headers.get("authorization", "")
    if not header:
        return ""
    scheme, _, value = header.partition(" ")
    # Схема регистронезависима (RFC 7235), значение — уже сам токен.
    return value.strip() if scheme.lower() == "bearer" else ""
```

### Обязательно проверить

- `backend/tests/` — прогнать весь набор. Тесты на cookie-путь должны
  пройти без изменений.
- Добавить тест: запрос с `Authorization: Bearer <валидный токен>` и **без**
  cookie открывает `/api/auth/me`; запрос с испорченным токеном даёт 401.
- Убедиться, что `session_revoked` и проверка `email_verified` продолжают
  работать для Bearer — они вызываются из `current_user` после
  `session_payload`, так что должны работать автоматически. Проверить явно.

### Как приложение получает токен

Эндпоинты входа (`/api/auth/login`, `/api/auth/verify-email`, `/api/auth/register`)
сейчас ставят cookie и возвращают только пользователя. Нужно **дополнительно**
вернуть токен в теле ответа.

Правка в `backend/routers/auth.py`, в трёх местах, где вызывается
`set_session_cookie`. Форма ответа расширяется, а не меняется:

```json
{
  "user": { "...": "..." },
  "token": "eyJhbGciOi..."
}
```

Кука при этом ставится как раньше — сайт не замечает разницы.

> **Важно:** не убирайте `set_session_cookie`. Сайт продолжает жить на cookie,
> и это единственный способ не трогать 86 клиентских компонентов.

---

## 1.2. CORS для нативных origin

### Проблема

`backend/server.py:74`:

```python
CORS_ORIGINS = [
    o for o in os.environ.get(
        "PINLY_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
]
```

Нативные запросы приходят без `Origin` браузера, либо с `exp://` (Expo dev),
либо не приходят вовсе (нативные HTTP-клиенты). CORS-префлайт для
`Authorization` нужно разрешить.

### Решение

```python
CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "PINLY_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8081",
    ).split(",")
    if o.strip()
]
```

И убедиться, что в `add_middleware(CORSMiddleware, ...)` есть:

```python
allow_headers=["Authorization", "Content-Type"],
allow_credentials=True,
```

`http://localhost:8081` — порт Metro/Expo dev-сервера. Для продакшена
нативные клиенты ходят без `Origin`, поэтому продакшен-домен добавлять не
нужно; но если появится веб-версия Expo — добавить.

### Проверка

```bash
curl -i -X OPTIONS https://<домен>/api/auth/me \
  -H "Origin: http://localhost:8081" \
  -H "Access-Control-Request-Method: GET" \
  -H "Access-Control-Request-Headers: authorization"
```

Ожидается `204`/`200` и `access-control-allow-headers` с `Authorization`.

---

## 1.3. Внешний адрес для API

### Проблема

Приложение не может обращаться к `127.0.0.1:8000` — это внутренний адрес
сервера. Публичным API становится сам сайт:

```
приложение → https://<домен>/api/* → (next.config.ts rewrites) → Python :8000
```

Это уже работает: `next.config.ts` перечисляет 15 префиксов в
`BACKEND_PREFIXES` и несколько точных путей в `BACKEND_EXACT`. Проверить, что
все нужные приложению префиксы там есть:

- `/api/auth` ✓
- `/api/boards` ✓
- `/api/likes` ✓
- `/api/pins` ✓
- `/api/uploads` ✓
- `/api/users` ✓
- `/api/notifications` ✓
- `/api/media` ✓
- `/api/comments` ✓
- `/api/chats` ✓
- `/api/messages` ✓
- `/api/tags` ✓
- `/api/reports` ✓
- `/api/admin` ✓ (нужно только если делаем админку в приложении — не делаем)
- `/api/groups` ✓

### Что требует отдельного внимания

Два роута живут в **Node**, а не в Python, и на них rewrites не действуют:

| Роут | Файл | Нужен приложению |
|---|---|---|
| `GET /api/feed` | `src/app/api/feed/route.ts` | **Да** — это лента |
| `GET /api/img` | `src/app/api/img/route.ts` | **Да** — это картинки |
| `POST /api/search/image` | `src/app/api/search/image/route.ts` | Да, если нужен фото-поиск |

Проблема: `/api/feed` читает сессию **из cookie**:

```typescript
const session = req.cookies.get(SESSION_COOKIE)?.value ?? null;
```

С Bearer-токеном персональная подборка не включится. Нужно научить его
принимать заголовок:

```typescript
// Сессия: приложение присылает Bearer, сайт — cookie. Обе формы ведут к
// одному токену, дальше getFeedPage разницы не видит.
const session =
  bearerFrom(req.headers.get("authorization")) ??
  req.cookies.get(SESSION_COOKIE)?.value ??
  null;
```

Где `bearerFrom` — маленький хелпер, положить в `src/lib/server/backend.ts`
рядом с `SESSION_COOKIE`.

`/api/img` сессии не требует — публичный прокси. Ничего менять не нужно.

---

## 1.4. Загрузка файлов

`apiCreatePin` (`src/lib/api/pins.ts:17`) собирает `FormData` и отправляет
multipart. В React Native `FormData` работает, но файл передаётся не как
`File`, а как объект:

```typescript
formData.append("files", {
  uri: asset.uri,
  name: asset.fileName ?? "photo.jpg",
  type: asset.mimeType ?? "image/jpeg",
} as unknown as Blob);
```

Порядок полей важен: сервер не знает имён, он знает **порядок слайдов**
(`sizes` — массив в том же порядке). При переносе сохранить порядок
`files` → `sizes` → остальные поля.

Бэкенд менять не нужно, но **проверить** на реальном устройстве: некоторые
Android-сборки шлют `Content-Type: image/jpeg` без имени файла, и FastAPI
может отвергнуть. Если так — добавить `name` явно.

---

## Критерий готовности фазы

- [ ] `python -m pytest backend/tests -q` — зелёный.
- [ ] `curl -H "Authorization: Bearer <token>" /api/auth/me` возвращает
      пользователя без cookie.
- [ ] `curl /api/auth/login` возвращает `token` в теле **и** ставит cookie.
- [ ] `curl -H "Authorization: Bearer <token>" "/api/feed?cursor=0"` отдаёт
      персональную подборку (проверить, что пины отличаются от анонимной).
- [ ] Сайт на `localhost:3000` продолжает работать: вход, лента, доски.
- [ ] CORS-префлайт с `Authorization` проходит.
