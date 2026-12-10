# Фаза 2. Каркас приложения

Результат фазы: приложение запускается на устройстве, показывает ленту,
логинится и хранит сессию между запусками.

---

## 2.1. Создание проекта

```bash
# Отдельная папка рядом с сайтом, не внутри: у Next и Expo разные
# node_modules и разные версии React (RN 0.7x требует React 19.x,
# Next 16 тоже — но lock-файлы должны быть раздельными).
cd ..
npx create-expo-app@latest pinly-mobile --template blank-typescript
cd pinly-mobile
```

Структура:

```
pinly-mobile/
├── app/                  # expo-router: файлы = маршруты
│   ├── _layout.tsx       # корневой layout: провайдеры
│   ├── (tabs)/           # вкладки
│   │   ├── _layout.tsx
│   │   ├── index.tsx     # лента
│   │   ├── subscriptions.tsx
│   │   ├── boards.tsx
│   │   └── profile.tsx
│   ├── (auth)/
│   │   ├── login.tsx
│   │   ├── signup.tsx
│   │   └── verify.tsx
│   ├── pin/[id].tsx
│   ├── board/[id].tsx
│   ├── group/[id].tsx
│   ├── messages/
│   │   ├── index.tsx
│   │   └── [chatId].tsx
│   ├── notifications.tsx
│   ├── search.tsx
│   └── settings.tsx
├── src/
│   ├── api/              # перенос src/lib/api
│   ├── theme/            # токены из globals.css
│   ├── components/       # UI
│   └── lib/              # утилиты
└── app.json
```

---

## 2.2. Зависимости

Устанавливать по одной группе, проверяя сборку после каждой.

```bash
# Навигация и шрифты
npx expo install expo-router react-native-safe-area-context react-native-screens \
  expo-linking expo-constants expo-status-bar

# Данные
npm i @tanstack/react-query

# Медиа
npx expo install expo-image expo-image-picker expo-video

# Хранение токена
npx expo install expo-secure-store

# Анимации и SVG
npx expo install react-native-reanimated react-native-svg

# Уведомления (можно отложить до фазы 5)
npx expo install expo-notifications expo-device
```

В `babel.config.js` — плагин Reanimated **последним в списке**:

```js
plugins: ["react-native-reanimated/plugin"],
```

В `app.json` — схема для deep links:

```json
{
  "expo": {
    "scheme": "pinly",
    "newArchEnabled": true
  }
}
```

---

## 2.3. Тема

Переносим **только токены** из `src/app/globals.css`. В вебе их ~20 штук в
двух блоках (`:root` и `[data-theme="dark"]`).

Прочитать из `globals.css`:

```
--accent          --accent-strong    --accent-fill      --accent-on
--background      --foreground       --surface          --surface-card
--surface-hover   --border           --muted            --danger
--scrim           --elev-card        --elev-overlay     --motion-ease
```

Создать `src/theme/tokens.ts`:

```typescript
// Токены перенесены из src/app/globals.css веб-проекта. Значения — те же,
// чтобы приложение и сайт не разъезжались по цвету. Новые цвета сюда не
// добавлять: сначала токен в веб, потом здесь.
export const light = {
  accent: "#2fbf9b",
  accentStrong: "#0f7f66",
  accentFill: "#0f7f66",
  accentOn: "#ffffff",
  background: "#ffffff",
  foreground: "#111111",
  surface: "rgba(0,0,0,0.05)",
  surfaceCard: "rgba(0,0,0,0.03)",
  surfaceHover: "rgba(0,0,0,0.07)",
  border: "rgba(0,0,0,0.08)",
  muted: "#565f6b",
  danger: "#d92d20",
} as const;

export const dark = {
  accent: "#2fbf9b",
  accentStrong: "#29b38f",
  accentFill: "#0b6b52",
  accentOn: "#ffffff",
  background: "#0e0f11",
  foreground: "#ececec",
  surface: "rgba(255,255,255,0.08)",
  surfaceCard: "rgba(255,255,255,0.05)",
  surfaceHover: "rgba(255,255,255,0.12)",
  border: "rgba(255,255,255,0.10)",
  muted: "#9ca3af",
  danger: "#f87171",
} as const;
```

Шкала отступов и радиусов — из того же CSS (`gap-4` = 16, `rounded-2xl` = 16
и т.д.). Завести как `spacing` и `radius`, а не хардкодить числа по экранам.

Провайдер темы:

```typescript
// Три состояния, как в вебе (ThemeToggle.tsx): светлая, тёмная, системная.
// Системная — это отсутствие ключа, а не третье значение: при смене темы ОС
// приложение должно последовать за ней без перезапуска.
```

Требования:

- `useColorScheme()` из `react-native` для системной темы.
- Выбор хранить в `AsyncStorage` (тема — не секрет).
- Слушать `Appearance.addChangeListener` при системном режиме.
- Пока тема не прочитана — не рендерить интерфейс (иначе вспышка светлого
  фона при старте в тёмной теме). Это реальная проблема на Android.

---

## 2.4. API-клиент

Перенести `src/lib/api/http.ts` почти дословно. Отличия:

### База URL

В вебе запросы относительные (`/api/feed`) — работает same-origin. В RN
относительных путей нет, нужен абсолютный адрес:

```typescript
// База API. В dev — адрес машины в локальной сети, а не localhost:
// localhost на телефоне указывает на сам телефон, и запрос уйдёт в никуда.
// Задать через .env: EXPO_PUBLIC_API_URL=http://192.168.0.162:3000
export const API_BASE = process.env.EXPO_PUBLIC_API_URL ?? "https://pinly.ru";

function url(path: string): string {
  return path.startsWith("http") ? path : `${API_BASE}${path}`;
}
```

> Для проверки на реальном телефоне узнать локальный IP машины
> (`ipconfig`) и прописать в `.env`. Эмулятор Android видит хост как
> `10.0.2.2`, iOS-симулятор — как `localhost`.

### Токен

```typescript
// Токен кладём в память и в SecureStore. В памяти — потому что читать
// Keychain на каждый запрос дорого (единицы миллисекунд, но на списке из
// 20 карточек это заметно); в SecureStore — чтобы пережить перезапуск.
let memoryToken: string | null = null;

export async function loadToken(): Promise<string | null> {
  if (memoryToken) return memoryToken;
  memoryToken = await SecureStore.getItemAsync(TOKEN_KEY);
  return memoryToken;
}

export function setToken(token: string | null): void {
  memoryToken = token;
  if (token) void SecureStore.setItemAsync(TOKEN_KEY, token);
  else void SecureStore.deleteItemAsync(TOKEN_KEY);
}
```

В `requestJson` добавить заголовок:

```typescript
const token = await loadToken();
const headers: Record<string, string> = {
  ...(init?.body ? { "Content-Type": "application/json" } : {}),
  ...(token ? { Authorization: `Bearer ${token}` } : {}),
  ...(init?.headers as Record<string, string> | undefined),
};
```

### Что перенести без изменений

- `ApiError` с полями `status` и `serverMessage`.
- `isStatus()`.
- `onUnauthorized()` — механизм «сессия протухла», приложение должно
  разлогиниваться и вести на экран входа.
- `queryString()`.
- Разбор тела ошибки (`error` от Next, `detail` от FastAPI) — важно, потому
  что по `serverMessage` экран выбирает текст. Например `email_not_verified`.

### Что переписать

- `requestMultipart` — см. [01-backend-auth.md](01-backend-auth.md), раздел 1.4.
- `apiExportData` — в вебе скачивает файл. В RN: сохранить в
  `FileSystem.documentDirectory` и открыть системный «Поделиться»
  (`expo-sharing`). Либо отложить.

---

## 2.5. Состояние сессии

Перенести `src/lib/state/session.tsx`. Логика та же, меняются три вещи:

| Веб | Нативное |
|---|---|
| `fetch('/api/auth/me')` на монтировании | то же, но с токеном из SecureStore |
| cookie ставит сервер | токен из тела ответа кладём в SecureStore |
| `enabled` = бэкенд настроен | то же (проверить `apiMe` на 503) |

Порядок старта:

```
1. Прочитать токен из SecureStore
2. Если токена нет → гость, показать ленту
3. Если есть → GET /api/auth/me
   - 200 → вошёл, положить пользователя в контекст
   - 401 → токен мёртв, стереть, гость
4. Только после этого рисовать интерфейс
```

Шаг 4 обязателен: иначе при старте мелькнёт «Войти», а через полсекунды
появится аватар — это выглядит как сбой.

---

## 2.6. Навигация

`expo-router`, группы маршрутов как в вебе:

```typescript
// app/_layout.tsx
// Провайдеры в том же порядке, что в веб-корне (src/app/layout.tsx):
// Toast → User → Boards → Likes. Порядок важен: Likes читает сессию,
// Boards читает сессию и лайки.
```

Вкладки (`(tabs)/_layout.tsx`) — по образцу
`src/components/layout/BottomNav.tsx`:

| Вкладка | Маршрут | Иконка |
|---|---|---|
| Главная | `/` | `IconCompass` |
| Подписки | `/subscriptions` | `IconHeart` |
| Доски | `/boards` | `IconFolder` |
| Группы | `/groups` | `IconUserPlus` |

В вебе на мобильном ровно эти четыре — переносить один в один, включая
активный цвет `accentStrong`.

Экраны без вкладки (модальные/стековые): пин, доска, профиль, чат,
уведомления, поиск, настройки.

---

## 2.7. Тост

Перенести `src/components/ui/Toast.tsx` на `react-native-reanimated` +
`SafeAreaView`. Требования:

- Появление снизу над вкладками, а не поверх них.
- `accessibilityLiveRegion="polite"` на Android, `AccessibilityInfo.announceForAccessibility` на iOS.
- Автоскрытие 4 секунды, но не во время `AccessibilityInfo.isReduceMotionEnabled` — там показывать дольше.

---

## Критерий готовности фазы

- [ ] `npx expo start` — приложение запускается на iOS-симуляторе и Android-эмуляторе.
- [ ] Вход по email/паролю работает, токен лежит в SecureStore.
- [ ] Перезапуск приложения — сессия на месте, без мелькания «Войти».
- [ ] Выход стирает токен и возвращает на ленту гостем.
- [ ] Тема переключается, системная следует за ОС, при старте нет вспышки.
- [ ] Вкладки переключаются, активная подсвечена мятным.
- [ ] Лента грузится (хотя бы первая страница через `fetchFeedPage`).
