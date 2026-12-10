# Фаза 5. Сборка и выпуск

Результат фазы: приложение в Google Play и App Store.

---

## 5.1. Иконки и заставка

Иконки для Android/iOS и заставки уже собираются скриптом проекта из знака
Pinly. Перед выпуском проверить результат на реальных устройствах: белый логотип
должен читаться на красном фоне, адаптивная иконка не должна обрезать знак.
Анимированная заставка со снегом и логотипом показывается поверх первого кадра
приложения; системная заставка остаётся статичной.

Файлы, которые должны существовать:

| Что | Размер | Куда |
|---|---|---|
| Иконка приложения | 1024×1024 PNG без альфы | `assets/icon.png` |
| Adaptive-иконка (Android) | 1024×1024 PNG, знак отдельно | `assets/adaptive-icon.png` |
| Знак системной заставки | 512×512 PNG с альфа-каналом | `assets/splash-icon.png` |
| Фавикон для web-превью | 96×96 PNG | `assets/favicon.png` |

Скрипт `npm run icons` генерирует текущие изображения из `pinly-web/public/brand/logo-mono.svg`.
Фактические настройки, включая красный фон и идентификаторы приложения,
хранятся в `pinly-app/app.json`.
В `ios.infoPlist` указано `ITSAppUsesNonExemptEncryption: false`: приложение
использует системное HTTPS/Keychain и не добавляет собственную криптографию.
Пересмотреть это значение перед подключением криптографических библиотек;
см. [разъяснение Apple](https://developer.apple.com/documentation/Security/complying-with-encryption-export-regulations).

`supportsTablet: false` — на планшете интерфейс придётся верстать заново,
не обещать того, чего нет.

---

## 5.2. Пуш-уведомления

После первой версии. Для первой публикации push отключён: сервер пока не
регистрирует device-токены и не отправляет уведомления через Expo Push API.

### Что нужно на бэкенде

1. **Таблица device-токенов.** Сейчас её нет. Нужна примерно такая:

```sql
CREATE TABLE devices (
  token TEXT PRIMARY KEY,        -- Expo push token
  user_id TEXT NOT NULL,
  platform TEXT NOT NULL,        -- 'ios' | 'android'
  created_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL
);
```

2. **Эндпоинты:** `POST /api/devices` (регистрация), `DELETE /api/devices/{token}`.
3. **Отправка:** при создании уведомления (`backend/notifications.py`)
   дополнительно слать пуш через Expo Push API
   (`https://exp.host/--/api/v2/push/send`).

### Что нужно в приложении

```typescript
// Разрешение спрашивать НЕ на старте, а после первого действия, которое
// создаёт уведомление (например, после первого лайка). На старте человек
// ещё не понимает, зачем ему пуши, и отказывает — второй раз система
// не спросит.
```

- `Notifications.getExpoPushTokenAsync()` → `POST /api/devices`.
- `Notifications.setNotificationHandler` — показывать баннер, когда
  приложение открыто.
- Тап по пушу → переход на нужный экран (`expo-router` + `useLastNotificationResponse`).

### Если пуши откладываются

Не регистрировать токены вовсе. Вторая версия. Ничего не сломается.

---

## 5.3. Universal links / App links

Чтобы ссылки вида `https://pinly.ru/pin/abc` открывались в приложении.

Нужно:

1. **Файл на сервере:** `public/.well-known/apple-app-site-association` (iOS)
   и `public/.well-known/assetlinks.json` (Android).
2. **Подпись:** `associatedDomains` в `app.json` для iOS,
   `intentFilters` для Android.
3. **Маршруты в `expo-router`:** пути уже совпадают с вебом
   (`/pin/[id]`), так что `app/pin/[id].tsx` подхватит ссылку.

Без этого ссылки из писем и чатов открывают сайт. Для первой версии —
приемлемо. Сообщить пользователю явно, что так задумано.

---

## 5.4. Сборка

### Разработка

```bash
npx expo start              # QR-код, Expo Go
npx expo start --dev-client # если нужны нативные модули вне Expo Go
```

### Тестовая сборка на устройство

```bash
npx eas build --profile preview --platform android
npx eas build --profile preview-store --platform ios
```

Текущий `eas.json` задаёт отдельные каналы `development`, `preview` и
`production`; Android preview собирается как APK, production — как app bundle.
Профиль `preview-store` собирает iOS IPA для TestFlight на preview-канале и
требует настроенные Apple Developer credentials.
Задайте в EAS environments `EXPO_PUBLIC_API_URL` и `EXPO_PUBLIC_SENTRY_DSN`.
Если API URL не задан в release, приложение использует production `https://pinly.ru`.

Форма профилей:

```json
{
  "build": {
    "preview": { "distribution": "internal", "channel": "preview" },
    "production": { "autoIncrement": true, "channel": "production" }
  }
}
```

### Публикация

```bash
npx eas build --profile production --platform all
npx eas submit --platform android
npx eas submit --platform ios
```

### Что нужно заранее

- **Аккаунт Expo** (бесплатный для сборки, платный для приоритета).
- **Apple Developer Program** — $99/год. Без него iOS-сборку нельзя
  поставить на устройство и нельзя опубликовать.
- **Google Play Console** — $25 разово.
- Скриншоты для сторов: 6.7" iPhone, 6.1" iPhone, телефон Android. Снять
  на реальном устройстве или симуляторе в нужных разрешениях.
- Тексты карточки и скриншот-лист: [08-store-listing.md](08-store-listing.md).

---

## 5.5. Обновления без ревью

OTA-обновления (`expo-updates`) позволяют править JS-код без публикации в
сторе. Правила:

- **Можно** менять: тексты, цвета, вёрстку, логику.
- **Нельзя** менять: нативный код, разрешения, версию SDK.

В `pinly-app/app.json` уже настроены `expo-updates`, URL проекта EAS и
`runtimeVersion: { "policy": "appVersion" }`. Профили preview и production
разведены по каналам в `eas.json`. Обновление сначала отправлять в preview,
проверять на установленной preview-сборке, затем публиковать в production.
Нативные изменения (SDK, разрешения, нативные модули) требуют новой сборки.

См. [официальный порядок настройки EAS Update](https://docs.expo.dev/eas-update/getting-started/).

---

## 5.6. Отчёты о сбоях

`@sentry/react-native` подключён в корневом layout и config plugin. Отправка
включается при наличии `EXPO_PUBLIC_SENTRY_DSN`; задайте переменную отдельно
для preview и production в окружениях EAS. По умолчанию персональные данные
не отправляются.

Для читаемых stack trace задайте `SENTRY_ORG`, `SENTRY_PROJECT` и
`SENTRY_AUTH_TOKEN` в EAS. Токен должен быть secret. Перед публикацией
проверить получение тестового исключения на preview-сборке и загрузку
source maps. Инструкция: [Expo + Sentry](https://docs.expo.dev/guides/using-sentry/).

---

## 5.7. Проверка перед релизом

Чек-лист, который нельзя пропускать:

- [ ] Чистая установка на устройство, где приложение никогда не было.
- [ ] Красная заставка со снегом завершается до показа основного интерфейса.
- [ ] После подтверждения регистрации обучение показывается; пропуск и
      завершение приводят в приложение, повторный вход обучение не повторяет.
- [ ] Вход, лента, пин, сохранение — с нуля, без прогретого кэша.
- [ ] Создание пина с фото и по ссылке; отказ в доступе к фото; повторная
      отправка после ошибки сети.
- [ ] Медиатека: загрузка, обновление списка и подтверждение удаления.
- [ ] Переключение светлой/тёмной темы на каждом экране.
- [ ] Поворот экрана (если разрешён) и маленький экран (iPhone SE).
- [ ] Плохая сеть: включить авиарежим, проверить, что ошибки понятные.
- [ ] Медленная сеть (Throttle в dev-меню) — не выглядит ли приложение
      зависшим.
- [ ] Клавиатура: все поля ввода не перекрываются.
- [ ] Safe-area: на iPhone с «челкой» ничего не обрезано снизу.
- [ ] Права: отказ в доступе к галерее не ломает загрузку аватара.
- [ ] Выход и повторный вход.
- [ ] Удаление аккаунта (на тестовом).
- [ ] Ссылка восстановления пароля открывает сайт и это явно написано в приложении.
- [ ] `EXPO_PUBLIC_API_URL` у preview/production указывает на production API,
      а не на локальную сеть разработчика.
- [ ] Размер бандла: `npx expo export` — не больше ~50 МБ, иначе часть
      пользователей не установит.

---

## 5.8. Что делать после релиза

- **Крэши:** проверить дашборд Sentry и алерты после внутреннего выпуска.
- **Аналитика:** в вебе есть `/api/ev` (события продукта,
  `backend/events.py`). Переиспользовать: приложение шлёт те же события,
  сводка уже готова.
- **Обновления:** OTA для правок, полный релиз — раз в 2–4 недели.

---

## Критерий готовности фазы

- [ ] Сборка проходит для обеих платформ.
- [ ] Приложение установлено на реальные iOS и Android устройства.
- [ ] Внутреннее тестирование (TestFlight / internal track) пройдено.
- [ ] Скриншоты и описание для сторов готовы.
- [ ] Sentry DSN и секреты source map настроены, тестовая ошибка видна в Sentry.
- [ ] OTA-обновление проверено на установленной preview-сборке: правка текста
      доезжает без переустановки.
- [ ] Описания магазинов подготовлены; скриншоты сняты на устройствах.

## Текущая готовность на 09.12.2026

- TypeScript проходит, Expo export собрал web, iOS и Android.
- Первая Android preview-сборка завершилась ошибкой: Sentry пытался загрузить
  sourcemaps без `SENTRY_ORG`. В `pinly-app/app.config.js` upload теперь
  отключается, пока не заданы `SENTRY_ORG`, `SENTRY_PROJECT` и
  `SENTRY_AUTH_TOKEN`; после этого Android preview успешно собрался. Установить
  [APK](https://expo.dev/artifacts/eas/G2IKdjjgsRvc-Tac9zEdcN1QFzlp2SXraTL_PjK5COg.apk)
  или открыть [страницу build 65b35a34](https://expo.dev/accounts/janekx2/projects/pinly-app/builds/65b35a34-5960-4357-a5f1-ce73d6adb2c9).
- Для iOS настроен `preview-store`, но удалённая сборка остановилась:
  отсутствует проверенный Apple distribution certificate. Его нужно настроить
  через Apple Developer credentials в EAS перед следующим запуском.
- `EXPO_PUBLIC_API_URL=https://pinly.ru` установлен в EAS environments preview
  и production.
- Sentry SDK подключён, но без `EXPO_PUBLIC_SENTRY_DSN` отчёты не отправляются.
  Source map upload включится только после настройки `SENTRY_ORG`,
  `SENTRY_PROJECT` и secret `SENTRY_AUTH_TOKEN`.
- Реальная установка на iOS/Android, OTA-проверка и магазинные скриншоты ещё
  не выполнены.
