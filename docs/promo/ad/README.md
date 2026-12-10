# Рекламный ролик Pinly: сборка

Ролик собирается кодом: страница на three.js отдаёт кадр по времени, Playwright
снимает кадры, ffmpeg кодирует MP4. Никакой анимации в браузере — только
детерминированный рендер, поэтому результат воспроизводится.

## Что получилось

Версия 4 — премиальная подача: редакционная композиция (текстовая колонка
слева, живой интерфейс приложения в макете телефона справа), кинетические
карточки, мягкий наезд камеры, музыка пользователя и звуковые эффекты CC0.
Запись интерфейса ведётся с продакшен-сборки — dev-бейджа в кадре нет.

| Файл | Хронометраж | Формат | Что это |
| --- | --- | --- | --- |
| `../out/pinly-ad-premium-master-v4.mp4` | 31 с | 1920×1080 | **версия 4: премиальная сцена, музыка и SFX** |
| `../out/pinly-ad-premium-vertical-v4.mp4` | 31 с | 1080×1920 | версия 4, вертикальный |
| `../out/pinly-ad-premium-square-v4.mp4` | 31 с | 1080×1080 | версия 4, квадрат |
| `../out/pinly-ad-master-v3.mp4` | 30 с | 1920×1080 | анимация + телефон + музыка и SFX |
| `../out/pinly-ad-vertical-v3.mp4` | 16 с | 1080×1920 | то же, вертикальный |
| `../out/pinly-ad-square-v3.mp4` | 16 с | 1080×1080 | то же, квадрат |
| `../out/pinly-ad-master-v2.mp4` | 31 с | 1920×1080 | версия 2: телефон без музыки пользователя |
| `../out/pinly-ad-vertical-v2.mp4` | 16 с | 1080×1920 | версия 2 |
| `../out/pinly-ad-square-v2.mp4` | 16 с | 1080×1080 | версия 2 |
| `../out/pinly-ui-master.mp4` | 58 с | 1920×1080 | сплошная запись интерфейса (скринкаст) |
| `../out/pinly-ui-vertical.mp4` | 59 с | 1080×1920 | скринкаст, вертикальный |
| `../out/pinly-ui-square.mp4` | 72 с | 1080×1080 | скринкаст, квадрат |
| `../out/pinly-ad-master-30s.mp4` | 30 с | 1920×1080 | первая версия, только анимация |
| `../out/pinly-ad-vertical-15s.mp4` | 15 с | 1080×1920 | первая версия |
| `../out/pinly-ad-square-15s.mp4` | 15 с | 1080×1080 | первая версия |

Сценарий и тексты — в [../ad-plan.md](../ad-plan.md).

## Структура

```
ad/
  index.html         — разметка, оверлеи, стили под каждый формат
  js/main.js         — сборка сцен, renderAt(t), подписи
  js/timeline.js     — таймлайн: сцены, подписи, форматы
  js/kit.js          — карточки, маски, тени, текст на canvas
  js/rng.js          — детерминированный ГПСЧ и easing
  js/scenes/*.js     — шесть сцен ролика
  assets/img/*.jpg   — фотографии (см. assets/credits.json)
  assets/fonts/      — Geist
  assets/logo.svg    — знак из public/brand
  assets/audio/      — сгенерированная дорожка
  vendor/three.*.js  — three.js r187, вендорен локально
  render.mjs         — съёмка кадров через Playwright
  make-audio.py      — генерация звука
  record-ui.mjs      — запись интерфейса на десктопе (1920×1080)
  record-mobile.mjs  — запись интерфейса в мобильном окне (390×844)
  phone-scene.html   — макет телефона с мобильной записью внутри
  record-phone-scene.mjs — съёмка сцены с телефоном (16:9 / 9:16 / 1:1)
  premium-scene.html — премиальная сцена: карточки + макет телефона (v4)
  record-premium-scene.mjs — съёмка премиальной сцены (16:9 / 9:16 / 1:1)
  make-v3.py         — сборка версии 3: монтаж, музыка, звуковые эффекты
  make-v4.py         — сборка версии 4: обрезка, наезд, музыка, SFX
  assets/phone/      — клип внутри макета телефона и готовые сцены
  assets/music/      — музыка пользователя (user-track.mp3)
  assets/sfx/        — звуковые эффекты CC0 + credits.json
```

## Контракт рендера

- `window.renderAt(t)` — выставляет сцену в момент `t` (секунды) и рисует кадр.
  `requestAnimationFrame` в логике нет.
- Случайность — только через `mulberry32` с фиксированным seed, `Math.random`
  запрещён. Один и тот же `t` всегда даёт один и тот же кадр.
- `window.__ready = true` — сигнал, что текстуры и шрифты загружены.
- Формат выбирается параметром `?format=master|vertical|square`.

## Сборка

```bash
# 1. Звук (30 с для мастера, 15 с для коротких версий)
python docs/promo/ad/make-audio.py 30
python docs/promo/ad/make-audio.py 15

# 2. Кадры
node docs/promo/ad/render.mjs --format=master   --fps=30
node docs/promo/ad/render.mjs --format=vertical --fps=30
node docs/promo/ad/render.mjs --format=square   --fps=30

# 3. Кодирование
ffmpeg -y -framerate 30 -i %TEMP%/pinly-frames-master/%05d.jpg \
  -i docs/promo/ad/assets/audio/master-mix.wav \
  -c:v libx264 -crf 18 -preset medium -pix_fmt yuv420p \
  -c:a aac -b:a 192k -movflags +faststart -shortest \
  docs/promo/out/pinly-ad-master-30s.mp4
```

`render.mjs` сам поднимает локальный сервер, поэтому страницу открывать руками
не нужно. Кадры пишутся во временную папку, в репозиторий не попадают.

## Запись интерфейса и сцена с телефоном

Записи берут настоящее приложение: нужен поднятый стенд (`npm run dev` и
`python -m uvicorn backend.app:app --port 8000`) и файл сессии
`%TEMP%/pinly-cookie.txt` (`name=value`).

```bash
# 1. Скринкаст десктопа и мобильной версии
node docs/promo/ad/record-ui.mjs --format=master
node docs/promo/ad/record-mobile.mjs

# 2. Клип для телефона (пин → сохранение → выбор доски)
ffmpeg -y -ss 13.2 -t 8.8 -i %TEMP%/pinly-ui-phone/pinly-ui-phone.webm \
  -c:v libx264 -crf 18 -pix_fmt yuv420p -movflags +faststart \
  docs/promo/ad/assets/phone/clip.mp4

# 3. Сцена с макетом телефона
node docs/promo/ad/record-phone-scene.mjs --format=master  --seconds=9.5
node docs/promo/ad/record-phone-scene.mjs --format=vertical --seconds=9.5

# 4. Версия 2: сцена телефона вклеена вместо «стены идей»
ffmpeg -y -i docs/promo/out/pinly-ad-master-30s.mp4 -i %TEMP%/phone-scene-master.mp4 \
  -filter_complex "[0:v]trim=0:10,setpts=PTS-STARTPTS,fps=30[a];\
[1:v]trim=0:8,setpts=PTS-STARTPTS,fps=30[b];\
[0:v]trim=16:30,setpts=PTS-STARTPTS,fps=30[c];\
[a][b]xfade=transition=fade:duration=0.45:offset=9.55[x1];\
[x1][c]xfade=transition=fade:duration=0.45:offset=17.10[v]" \
  -map "[v]" -c:v libx264 -crf 19 -preset medium -pix_fmt yuv420p -r 30 \
  %TEMP%/ad-v2-video.mp4

python docs/promo/ad/make-audio.py 32
ffmpeg -y -i %TEMP%/ad-v2-video.mp4 -i docs/promo/ad/assets/audio/master-mix.wav \
  -c:v copy -c:a aac -b:a 192k -shortest -movflags +faststart \
  docs/promo/out/pinly-ad-master-v2.mp4
```

Границы склейки — границы сцен таймлайна: «стена идей» в мастере идёт с 10-й по
16-ю секунду, в вертикали и квадрате — с 5-й по 8-ю (сцены сжаты вдвое).

## Версия 4: премиальная сцена

Версия 4 пересобрана с нуля: вместо монтажа анимации и сцены — одна цельная
композиция, в которой живой интерфейс приложения играет в макете телефона, а
слева идут кинетические карточки. Тексты и тайминг карточек привязаны к
`video.currentTime`, поэтому надписи всегда совпадают с тем, что происходит
в интерфейсе.

Сцена: `premium-scene.html` (одна вёрстка на 16:9, 9:16 и 1:1, размеры в vh).

### Порядок сборки

```bash
# 0. Поднять продакшен-сборку (dev-бейдж попадает в кадр при записи)
npm run build
npx next start -p 3100

# 1. Снять интерфейс (логин → лента → сохранение → доски → «Поделиться»)
node docs/promo/ad/record-mobile.mjs

# 2. Вырезать клип для макета телефона
ffmpeg -y -ss 11 -t 27.5 -i %TEMP%/pinly-ui-phone/pinly-ui-phone.webm \
  -c:v libx264 -preset medium -crf 18 -pix_fmt yuv420p -movflags +faststart \
  docs/promo/ad/assets/phone/clip.mp4

# 3. Снять премиальную сцену в трёх форматах
node docs/promo/ad/record-premium-scene.mjs --format=master  --seconds=32
node docs/promo/ad/record-premium-scene.mjs --format=vertical --seconds=32
node docs/promo/ad/record-premium-scene.mjs --format=square   --seconds=32

# 4. Собрать ролик: обрезка, наезд, музыка, звуковые эффекты
PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v4.py --format=master
PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v4.py --format=vertical
PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v4.py --format=square
```

### Две находки, которые стоит знать

- **Белая заглушка при переходе на страницу доски.** На холодном кэше
  клиентский переход показывает пустую страницу — в ролике это белый кадр
  посреди сцены. `record-mobile.mjs` теперь прогревает маршрут до начала
  записи (заход на `/board/<id>` через API и возвращение в ленту).
- **Видео внутри 3D-поворота.** На большом вертикальном экране Chromium
  иногда отдаёт пустой кадр видео слоя. В вертикали и квадрате телефон
  повёрнут без 3D (`rotate(-1.5deg)`), в 16:9 остаётся объёмный наклон.

### Тайминг и звук

Карточки идут по таймингу клипа интерфейса: 0.3 с — «Сохраняйте то, что
вдохновляет», 6.2 с — «Нашли идею — она ваша», 10.2 с — «Нажали — и всё
сохранено», 13.8 с — «Своя доска для каждой мечты», 17.2 с — «Всё, что
вдохновило, — в одном месте», 21.0 с — «Покажите близким», 27.0 с — финальная
карточка.

Музыка берётся с 30.5-й секунды трека (сильная ровная доля), приглушается на
4 дБ, звуковые эффекты выровнены по пику и подняты на 8–11 дБ над фоном.
Итог: −13.9 LUFS, true peak −3.4 dBFS.

## Версия 3: монтаж, музыка и звуковые эффекты

`make-v3.py` собирает финальный ролик из трёх кусков: анимация → сцена с
телефоном → анимация. Анимация идёт с медленным наездом и дрейфом камеры,
телефон — в середине, переходы: вспышка (fadewhite) и уход в темноту
(fadeblack).

```bash
PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v3.py --format=master
PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v3.py --format=vertical
PYTHONIOENCODING=utf-8 python docs/promo/ad/make-v3.py --format=square
```

Музыка режется с 30.22-й секунды трека — это сильная доля, с которой начинается
новая часть. Поверх кладутся звуковые эффекты по точкам монтажа; моменты
нажатия «Сохранить» (2.5 с) и открытия меню досок (5.4 с) измерены по кадрам
сцены с телефоном.

Итог: −14 LUFS, true peak −1.4 dBFS.

### Где брать звуки

Из песочницы интернета нет, но у браузера есть: через Openverse API по
лицензии `cc0` находятся файлы Freesound, а скачать их можно через
`fetch` и передать в локальный приёмник (маленький HTTP-сервер на
`127.0.0.1:8767`, принимающий POST). Использованные звуки — в
`assets/sfx/`, список источников — в `assets/sfx/credits.json` (все CC0,
атрибуция не требуется).

## Правка ролика

- **Тексты** — `js/timeline.js` (время в секундах внутри сцены).
- **Содержание сцен** — `js/scenes/*.js`: `hero` (кухня), `save` (сохранение),
  `wall` (стена идей), `board` (доска), `share` (переписка), `final` (финал).
- **Фотографии** — заменить файлы в `assets/img/` и поправить список в
  `js/main.js` (`IMAGE_NAMES`) и в сценах.
- **Домен в финале** — `premium-scene.html`, элемент `.cta` (сейчас заглушка
  `pinly.example`); в анимационной версии — `index.html`, элемент `#cta`.
- **Сцена с телефоном** — `phone-scene.html`: текст, макет устройства, размеры
  (в vh, поэтому одна вёрстка работает в 16:9, 9:16 и 1:1).
- **Цвета** — `index.html` (CSS-переменные в `:root` блоке кадра) и
  `js/kit.js` (`warmBackground`).

## Лицензии

Все фотографии в `assets/img/` взяты из кэша ленты (Openverse, Wikimedia
Commons) и имеют лицензии CC BY или CC BY-SA: атрибуция обязательна, поэтому
в финальном кадре есть строка с источниками, а полный список — в
`assets/credits.json`. Фото под лицензиями NC и ND в ролик не попали.

Музыка синтезируется скриптом `make-audio.py`, поэтому сторонних лицензий на
звук нет. В версии 3 вместо неё используется трек пользователя
(`assets/music/user-track.mp3`) — права на него подтверждает автор.
