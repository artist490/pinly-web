# Промпт для агента: завершить нативное приложение Pinly (архив)

> Этот handoff создан до переноса чата, групп, поиска по фото, сезонной
> заставки и onboarding. Не использовать приведённый ниже список задач как
> актуальный: он содержит завершённые пункты. Текущее состояние и следующий
> этап см. в [04-screens.md](04-screens.md), [05-release.md](05-release.md)
> и README нативного проекта.

> Отдать агенту целиком, одним сообщением. Он рассчитан на агента, который
> видит оба проекта, но не участвовал в предыдущих сессиях.

---

Ты продолжаешь разработку нативного приложения Pinly (React Native / Expo).

## Контекст

Два проекта рядом:

- `D:\мониторинг\pinly-web` — сайт (Next.js 16 + Python FastAPI). Источник
  правды по API и бизнес-логике. Работает, менять без нужды нельзя.
- `D:\мониторинг\pinly-app` — приложение (Expo SDK 58, react-native 0.88.1,
  expo-router). Здесь и работаешь.

Приложение — ещё один клиент того же бэкенда: ходит на `…/api/*`, как браузер.
Нового бэкенда нет, схема БД не меняется.

## Что уже готово (не переделывай)

Инфраструктура:

- Тема: `src/theme/tokens.ts`, `ThemeProvider.tsx` (светлая/тёмная/системная)
- 25 иконок: `src/components/icons.tsx` — все из веба
- Компоненты: `Button`, `Text`, `Card`, `Switch`, `TextInput`, `Skeleton`,
  `States.tsx` (`EmptyState`/`ErrorState`), `Avatar`, `Badge`,
  `ConfirmSheet` (подтверждение листом), `ModalSheet` (универсальный лист)
- Утилиты: `src/lib/plural.ts` (`countLabel`, `pinCountLabel`,
  `boardPinCount`), `src/lib/time.ts` (`timeAgo`),
  `src/lib/notification-labels.ts`, `src/lib/web-download.ts`
- `MasonryColumns` — две колонки с балансировкой высот, меряет ширину через
  `onLayout`, принимает `horizontalPadding` и `renderCard`
- `PinCard` (проп `onLongPress`), `MediaCarousel` (FlatList + expo-video)
- `src/api/http.ts` — `requestJson`, `requestMultipart`, `ApiError`,
  `isStatus`, `onUnauthorized`, Bearer-токен, фолбэк на localStorage на web
- `src/state/session.tsx` (`useUser`), `src/state/likes.tsx` (`useLikes`)

Экраны:

- Лента `app/(tabs)/index.tsx` — бесконечная прокрутка, 4 состояния,
  шапка с колокольчиком (бейдж непрочитанных) и аватаром
- Вход/регистрация `app/login.tsx`, `app/signup.tsx`, `EmailCodeStep`
- Пин `app/pin/[id].tsx` — карусель, лайк, сохранение, переход в комментарии
  и в профиль автора
- Комментарии `app/comments/[pinId].tsx` — ответы, лайки, удаление
- Доски `app/(tabs)/boards.tsx`, доска `app/board/[id].tsx`
- Профиль `app/profile/[id].tsx` — свой/чужой, подписка, редактор аватара
- Подписки `app/(tabs)/subscriptions.tsx`
- Уведомления `app/notifications.tsx`
- Настройки `app/settings.tsx` — уведомления, пароль, тема, экспорт, удаление
- `SaveSheet` — сохранение пина на доску, создание доски на месте

API-модули: `auth`, `boards`, `feed`, `http`, `likes`, `notifications`,
`pin`, `pin-detail`, `social`.

## Задача: закрыть остаток фазы 4

Порядок — по ценности. Один экран — один коммит, после каждого
`npx tsc --noEmit` и проверка в web-превью.

### 1. Поиск — `app/search.tsx` (пункт 4.8 плана)

Текстовый поиск, самый дешёвый по работе и заметный по ценности.

- Поле ввода + выдача. Источник — тот же роут ленты:
  `GET /api/feed?q=…&cursor=N` → `{ pins, nextCursor }`. В `src/api/feed.ts`
  уже есть `fetchFeedPage({ cursor, q, category })` — переиспользовать.
- Выдача — тот же `MasonryColumns` + `PinCard`, та же бесконечная прокрутка
  и те же 4 состояния, что в ленте. Логику ленты **вынести в общий хук**
  (например `src/lib/useFeed.ts`), а не копировать из `app/(tabs)/index.tsx`:
  копия разъедется при первой же правке.
- Пустая выдача: «По запросу «{q}» ничего не нашлось. Попробуйте категорию
  или тег.» + кнопка «Вернуться в ленту» (тексты из веба,
  `src/app/search/SearchClient.tsx`).
- Популярные теги: `GET /api/tags/popular?limit=12` →
  `{ tags: [{ tag, count }] }`. Показывать чипами под полем, пока запрос
  пустой. Тап по чипу подставляет запрос. **Осторожно:** на живом бэкенде
  эндпоинт может вернуть `{"tags":[]}` — это не ошибка, блок просто не рисуется.
- Пины по тегу, если решишь добавить переход: `GET /api/tags/{tag}/pins?limit=60`
  → `{ pins }`.
- Точка входа: иконка лупы в шапке ленты рядом с колокольчиком.
- Фото-поиск (`POST /api/search/image`, multipart) — **не сейчас**, это
  вторая итерация (см. 4.8).

### 2. Группы — `app/(tabs)/groups.tsx` и `app/group/[id].tsx` (4.6)

Самый большой кусок. 13 эндпоинтов, `GroupView.tsx` в вебе — 415 строк.
API-модуль перенести в `src/api/groups.ts` **дословно** из
`pinly-web/src/lib/api/groups.ts`, поменяв только сериализацию тела
(`requestJson` сериализует сам, `JSON.stringify` руками не нужен).

Типы (уже описаны в вебе, копировать как есть):

```typescript
type GroupRole = "owner" | "poster" | "member";
type Group = { id, title, description, category, createdAt,
               membersCount, pinsCount, owner: { id, name } };
type MyGroup = Group & { myRole: GroupRole };
type PublicGroup = Group & { pins: Pin[]; myRole: GroupRole | null };
type GroupMember = { id, name, avatarUrl, role, joinedAt, canManage };
```

Эндпоинты:

| Метод | Путь | Тело / ответ |
|---|---|---|
| GET | `/api/groups?category=&q=` | `{ groups: Group[] }` — публичный каталог |
| GET | `/api/groups/mine` | `{ groups: MyGroup[] }` |
| GET | `/api/groups/postable` | `{ groups: { id, title }[] }` — куда можно публиковать |
| POST | `/api/groups` | `{ title, description?, category? }` → `{ group }` |
| GET | `/api/groups/{id}` | `{ group: PublicGroup }`, 404 — группы нет |
| PATCH | `/api/groups/{id}` | `{ title, description, category }` → `{ group }` |
| DELETE | `/api/groups/{id}` | 204 |
| POST | `/api/groups/{id}/join` | `{}` → `{ ok }` |
| POST | `/api/groups/{id}/leave` | `{}` → `{ ok }` |
| GET | `/api/groups/{id}/members` | `{ members: GroupMember[] }` |
| POST | `/api/groups/{id}/members/{userId}/role` | `{ role: "poster" \| "member" }` |
| PUT | `/api/groups/{id}/pins/{pinId}` | тело — **целиком объект `Pin`** |
| DELETE | `/api/groups/{id}/pins/{pinId}` | 204 |

Роли: `owner` — создатель, `poster` — может публиковать, `member` — только
смотреть. `canManage` у участника приходит с сервера — не вычисляй сам.
`myRole === null` — не состоишь в группе.

Экран списка (по образцу `pinly-web/src/app/groups/page.tsx`):

- «Мои группы» — сетка карточек: название, описание (2 строки), «N участников ·
  M пинов», чип категории. Удаление — только при `myRole === "owner"`.
- «Найти по тематике» — чипы категорий + карточки чужих групп. Свои в
  каталоге не дублировать.
- Создание — листом (`ModalSheet`): название, категория, описание.
- Категории — **12 названий из `pinly-web/src/lib/categories.ts`**:
  Интерьер, Рецепты, Путешествия, Мода, Искусство, Природа, Архитектура,
  Рукоделие, Фитнес, Книги и рабочее место, Мемы, Обои. В приложении нужен
  только массив имён (`src/lib/categories.ts`), без SEO-текстов.
- Гость: `EmptyState` с кнопкой входа, как на досках.

Экран группы (`app/group/[id].tsx`, по образцу `GroupView.tsx`):

- Шапка: название, описание, «N участников · M пинов», автор, роль.
- Действия по роли: `myRole === null` → «Вступить»; `member` → «Выйти»;
  `poster` → «Выйти» + возможность публиковать; `owner` → переименовать,
  удалить группу, управлять ролями.
- Лента пинов группы — `MasonryColumns` + `PinCard`. Убрать пин — долгим
  нажатием, если `myRole` даёт право публиковать (по образцу доски).
- Участники — отдельным листом: `Avatar`, имя, роль (`ROLE_LABEL`:
  владелец / может публиковать / участник), кнопка смены роли при `canManage`.
- Тексты ошибок из веба: «Такой группы нет.», «К списку групп»,
  «Не удалось создать группу.», «Не удалось удалить группу.».

### 3. Публикация пина в группу — в `SaveSheet`

В вебе это вторая секция того же листа сохранения
(`pinly-web/src/components/pin/SaveControls.tsx`): доски и группы рядом.
Добавить в `src/components/SaveSheet.tsx` блок «В группу»:
`apiPostableGroups()` → строки с галочкой → `apiAddGroupPin(groupId, pin)`.
Секция не рисуется, если групп нет. Тексты: «Сохранено в группу «…»»,
«Не удалось сохранить в группу.».

### 4. Чат — `app/chats.tsx` и `app/chat/[id].tsx` (4.7)

API — `src/api/chats.ts`, перенос из `pinly-web/src/lib/api/chats.ts`.
Тело сообщения: `{ kind: "text", text }` или `{ kind: "pin", pinId, pinData }`
(ключи camelCase — это pydantic-модель `ChatMessageBody`).

Типы:

```typescript
type ChatParty = { id: string; displayName: string; avatarUrl: string | null };
type LastMessage = { kind: "text" | "pin"; text: string | null;
                     senderId: string; createdAt: number; pinTitle: string | null };
type ApiChat = { id: string; member: ChatParty; lastMessage: LastMessage | null;
                 unread: number; updatedAt: number };
type ApiChatMessage = { id: string; chatId: string; senderId: string;
                        kind: "text" | "pin"; text: string | null;
                        pin: { id: string; card: Pin | null } | null;
                        createdAt: number };
```

Эндпоинты: `GET /api/chats` → `{ items }`, `POST /api/chats` `{ userId }` →
`{ chat }` (идемпотентно), `GET /api/chats/{id}` → `{ chat }`,
`GET /api/chats/{id}/messages?after=&before=&limit=` → `{ messages }`,
`POST /api/chats/{id}/messages`, `POST /api/chats/{id}/read` (204),
`GET /api/chats/unread` → `{ unread }`, `DELETE /api/messages/{id}` (204).

Список чатов:

- `FlatList` карточек: аватар, имя, превью последнего сообщения, время
  (`timeAgo`), бейдж непрочитанных. У пина-сообщения превью — `pinTitle`.
- Обновление — опрос раз в 30 с (в вебе 15 с; на телефоне реже, чтобы не
  жечь батарею). **Останавливать опрос при `AppState !== "active"`** —
  через `AppState` из `react-native` и `useFocusEffect` (вне фокуса тоже не
  опрашивать).
- Точка входа: бейдж непрочитанных на аватаре в шапке ленты либо отдельная
  иконка рядом с колокольчиком (`GET /api/chats/unread`).

Переписка:

- `FlatList` с `inverted` — новые снизу, прокрутка вверх подгружает историю
  (`?before=<createdAt самого старого>`).
- Опрос новых: `?after=<createdAt последнего>` раз в 3–5 с, пока экран в
  фокусе и приложение активно.
- `KeyboardAvoidingView`: `behavior="padding"` на iOS, `"height"` на Android
  (та же схема, что в `app/comments/[pinId].tsx` — копируй оттуда).
- Отправка текста и пина. Пин отправляется из экрана пина: кнопка «Отправить
  в чат» → лист со списком чатов / «Начать новый» (по `userId` автора пина).
- `POST /read` при открытии и при появлении новых сообщений.
- Удаление своего сообщения — долгим нажатием, `DELETE /api/messages/{id}`.

### 5. Кнопка «Написать» в чужом профиле

В `app/profile/[id].tsx` у чужого профиля сейчас нет кнопки «Написать» —
её убрали, потому что не было чата. Теперь вернуть: `POST /api/chats`
с `{ userId }`, затем `router.push("/chat/" + chat.id)`.
Тексты: «Не удалось открыть чат — попробуйте ещё раз.» (из веба).

## Обязательные правила

1. **Не выдумывай контракты.** Все эндпоинты и поля есть в
   `pinly-web/src/lib/api/*.ts` и `backend/routers/*.py`. Открывай код при
   сомнении, не угадывай.

2. **Тексты ошибок копируй из веба**, не сочиняй свои. Пример: 404 на группе —
   «Такой группы нет.», а не «Ошибка».

3. **Гость не блокируется.** Просмотр открыт всем, закрытые действия (лайк,
   сохранение, подписка, вступление в группу, сообщение) ведут на вход с
   пояснением. Образец — `requireAuth()` в `app/pin/[id].tsx`.

4. **Комментарии по-русски, объясняют «почему»**, а не «что». Плотность — как
   в существующих файлах приложения.

5. **Один экран — один коммит.** После каждого приложение собирается:
   `npx tsc --noEmit` без ошибок и web-бандл отдаётся 200.

6. **Стили — только из токенов.** `useTheme()` → `tokens.foreground` и т.д.
   Хардкодных цветов нет.

7. **Тап-цель ≥ 44 px** (`MIN_TAP`), `accessibilityRole` и
   `accessibilityLabel` на всех кнопках.

8. **Переиспользуй, не копируй.** Лента поиска и лента группы — один хук.
   Листы — `ModalSheet`. Подтверждения — `ConfirmSheet`. Плюрализация —
   `countLabel`. Время — `timeAgo`.

9. **Загрузку экрана делай через `useFocusEffect`**, не `useEffect`: он
   срабатывает и на первом фокусе, и на возврате. Пара «useEffect +
   useFocusEffect» даёт двойной запрос.

## Как проверять

Окружение уже поднято:

- сайт: `http://localhost:3001` (dev, с CORS и Bearer)
- бэкенд: `http://localhost:8000`
- Metro: `http://localhost:8081`

Запуск приложения:

```bash
cd /d D:\мониторинг\pinly-app
EXPO_PUBLIC_API_URL=http://localhost:3001 npx expo start --web --port 8081
```

Сборка для проверки, что бандл цел:

```bash
curl -s -o /dev/null -w "%{http_code}\n" \
  "http://localhost:8081/node_modules/expo-router/entry.bundle?platform=web&dev=true&hot=false&lazy=true&transform.engine=hermes&transform.routerRoot=app&unstable_transformProfile=hermes-stable"
```

Глазами — Playwright из `pinly-web` (там лежит `playwright`), вьюпорт 390×844,
токен в `localStorage` под ключом `pinly.session`:

```js
await page.goto('http://localhost:8081', { waitUntil: 'domcontentloaded' });
await page.evaluate((t) => localStorage.setItem('pinly.session', t), token);
```

Тестового аккаунта нет — заводи сам через API:

```bash
# 1. регистрация
curl -s -X POST http://localhost:3001/api/auth/register -H "Content-Type: application/json" \
  -d '{"email":"qa1@example.com","password":"password123","display_name":"QA","consent":true}'
# 2. код письма (только dev-транспорт)
curl -s "http://localhost:3001/api/auth/dev/code?email=qa1@example.com"
# 3. подтверждение -> в ответе token
curl -s -X POST http://localhost:3001/api/auth/verify-email -H "Content-Type: application/json" \
  -d '{"email":"qa1@example.com","code":"123456"}'
```

Для чата нужны два аккаунта — второй заводи так же.

Проверять в каждом экране: гость, пустое состояние, ошибка сети (остановить
бэкенд), возврат на экран после действия.

## Грабли, на которые уже наступали

Проверено на практике — не переоткрывай заново.

**Платформа / Expo**

- `expo-secure-store` не работает на web: в `src/api/http.ts` уже есть
  фолбэк на `localStorage`. Не «чини» обратно.
- В tsconfig Expo **нет `lib.dom`**: `document`, `Blob`, `URL` не резолвятся.
  Не подключай `lib.dom` (это даст нативу чужие глобалы) — пиши минимальные
  типы через `globalThis`, как в `src/lib/web-download.ts`.
- `StyleSheet.absoluteFill` и `height: "100%"` внутри `FlatList` на web дают
  высоту 0. Размеры — через `onLayout`, числами.
- `scrollToOffset({ animated: true })` на web не порождает
  `onMomentumScrollEnd`: индекс ставь в самом обработчике тапа.
- `FormData` на web не понимает `{ uri, name, type }` (уходит
  `[object Object]`). Нужен настоящий `File` — `expo-image-picker` отдаёт его
  в `asset.file`.
- `accessible` на контейнере склеивает всё поддерево в один элемент
  доступности — кнопки внутри становятся недостижимы диктором.
- `router.push` с типизированными маршрутами не принимает склеенную строку:
  делай две ветки `push`, а не `as never`.

**Данные / API**

- `Comment.replies` у ответов **отсутствует** — сервер кладёт массив только в
  корневые комментарии. В `src/api/social.ts` тип уже помечен опциональным.
- Смена пароля — два независимых шага: `/api/auth/password` гасит сессии,
  затем `apiLogin`. Ошибку показывай только по первой операции
  (см. `PasswordSettings` в `app/settings.tsx`).
- Rate limit бэкенда живёт в памяти процесса: ~6 неудачных `login` → 429 на
  300 с, ~20 `register` → «too many attempts» на 10 мин. Для тестов заводи
  новых пользователей или перезапускай бэкенд.
- `curl -d` с кириллицей в Git Bash ломает JSON («There was an error parsing
  the body»). Пиши тело файлом: `node -e "fs.writeFileSync(...,'utf8')"` и
  `--data-binary @file`.
- `/api/img` читает параметр `u=`, а не `url=`.
- Внешние пины (`ov-`, `wc-`, `xkcd-`…) живут **только в Node**: деталь —
  `/api/pin-detail/{id}`, не `/api/pin/{id}` (тот путь — rewrite в Python).

**Раскладка**

- `MasonryColumns` меряет ширину через `onLayout`. Вложенный в ScrollView с
  отступами — передавай `horizontalPadding={0}`, иначе сетка промахнётся.
- Ширина карточек в сетке — `"47%"`, а не `"50%"`: проценты считаются от
  родителя, и с `gap` получается третья колонка.
- `flex: 1` в `EmptyState` внутри карточки растягивает блок на весь
  контейнер. Проп `fill` включай только когда состояние — единственное
  содержимое экрана.
- Высота карточки пина берётся из `pinImageSize(pin)` **до** загрузки
  картинки. Без этого masonry «прыгает».

**Чат (специфика)**

- `FlatList inverted` переворачивает и жест, и `contentOffset`: подгрузка
  истории — `onEndReached` при `inverted`, а не `onStartReached`.
- Опрос должен замолкать при `AppState !== "active"` и вне фокуса экрана,
  иначе батарея садится за час.
- `keyboardVerticalOffset` = высота шапки экрана, иначе поле уезжает под
  клавиатуру на iOS.

## Порядок и отчёт

Начни с поиска (пункт 1) — он самый короткий и сразу проверяет, что общий
хук ленты вынесен правильно. Затем группы, затем чат.

После каждого экрана: `npx tsc --noEmit`, web-бандл 200, прогон Playwright по
экрану (гость / вошедший / пусто / ошибка), скриншот. В конце — короткий
отчёт: что сделано, какие контракты пришлось уточнить по коду, что осталось.

Не трогай: ленту, пин, доски, профиль, уведомления, настройки, комментарии —
они готовы и проверены. Не меняй `pinly-web`, кроме случая, когда правка
нужна обоим клиентам (тогда объясни зачем). Не коммить `pinly-web`.
