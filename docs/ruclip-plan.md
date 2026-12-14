# Plan: локальные эмбеддинги через ruCLIP

**Цель:** убрать платный RouterAI и зависимость от внешнего API для умной ленты,
поиска по фото и поиска по описанию. Источник векторов — локальная модель
ruCLIP ViT-B/32-224 (Sber AI / SberDevices, 150M параметров, Apache-2.0).

Заменяет `docs/mobileclip-plan.md`: MobileCLIP отпал по лицензии (см. ниже).

## Почему не MobileCLIP

`apple/MobileCLIP-*`, `MobileCLIP2-*` и все ONNX-конверсии (`Xenova/mobileclip_s2`)
идут под Apple ML Research Model License. Дословно из LICENSE:

> «Research Purposes» does not include any commercial exploitation, product
> development or use in any commercial product or service.

Pinly — коммерческий продукт, значит модель использовать нельзя. Заодно
отпадают nllb-clip (`visheratin/*`, `immich-app/*`, CC-BY-NC-4.0) и
jina-clip-v2 (CC-BY-NC-4.0).

## Отвечая на вопрос: ruCLIP видит не только текст

ruCLIP — полноценный CLIP из двух башен, как у OpenAI:

| Компонент | Параметры | Выход |
|---|---|---|
| Vision tower | ViT-B/32, 12 слоёв, width 768, patch 32, вход 224×224 | 512-мерный вектор картинки |
| Text tower | 12 слоёв, width 512, 8 голов, контекст 77 | 512-мерный вектор текста |

Картинки он кодирует сам (это и есть «поиск по фото»), а текст — **только
русский**: токенизатор `bpe.model` и веса обучены на 240M русских пар. Ни
английского, ни мультиязычности нет. Практические следствия:

1. **Плюс:** поиск по фото больше не нужен vision-модели. Сейчас
   `src/lib/server/photo-search.ts` делает `captionImage()` → `embedTexts()` —
   два платных вызова. Станет: `embedImage(bytes)` → косинус по image-векторам
   пинов. `imageEmbeddingsWork()` уже есть в `providers/embeddings.ts`, менять
   контракт не нужно.
2. **Минус:** запрос латиницей («nike», «coffee») будет кодироваться плохо —
   модель таких подписей не видела. Решение: фолбэк на FTS5 + теги, если в
   запросе больше латиницы, чем кириллицы.
3. Векторы ruCLIP и OpenAI CLIP **несовместимы**, хотя размерность у обоих 512:
   пространства разные. Индекс нужно пересобрать целиком, смешивать слайсы
   нельзя.

## Проверенные факты по весам (HF API, файлы и лицензия)

- `ai-forever/ruclip-vit-base-patch32-224` — `pytorch_model.bin` 577 МБ (fp32,
  150M параметров), `bpe.model` 730 КБ, `config.json` (embed_dim 512,
  image_resolution 224, vocab 49408, CLIP-нормализация mean/std).
- Лицензия: **Apache-2.0** (`LICENSE.txt` в репозитории `ai-forever/ru-clip`),
  то есть коммерческое использование разрешено.
- Готовых int8-ONNX в 100–300 МБ нет (единственный ONNX-репозиторий —
  `ttkacheff/ruclip-vit-large-patch14-336-onnx`, это large ≈ 1.7 ГБ). Квантуем
  сами: динамическая квантизация даёт ≈ **150 МБ** на обе башни
  (vision ≈ 88 МБ + text ≈ 62 МБ), память в рантайме 200–350 МБ.
- Альтернатива-страховка, если ruCLIP не пройдёт литмус: `Xenova/clip-vit-base-patch32`
  vision int8 (84.5 МБ, MIT) + `sentence-transformers/clip-ViT-B-32-multilingual-v1`
  text int8 (129.1 МБ, Apache-2.0) = 214 МБ, 50+ языков.

## Что меняется в коде

1. **Поиск по фото** — `src/lib/server/photo-search.ts`: убрать `captionImage()`,
   считать вектор картинки напрямую. Vision-провайдер нужен только для подписей
   при индексации (`--images`), и то опционально.
2. **Поиск по описанию и лента** — `src/lib/server/feed.ts`: `embedTexts()` идёт
   в локальный сервис; профиль ленты — сумма image-векторов лайков/сохранений
   плюс text-векторы заголовков.
3. **Индекс** — `vectors.json` уже знает `kind: "text" | "image"`
   (`src/lib/server/vector-store.ts`), так что формат не меняется. Меняются
   `dim` 768 → 512 и `model` → `local-ruclip-b32-int8`.
4. **Рассинхрон версий** — сейчас Node `STORE_VERSION = 3`
   (`src/lib/server/vector-store.ts`), Python `STORE_VERSION = 2`
   (`backend/embeddings.py`): индекс, собранный Python-джобой, Node выбрасывает.
   Чиним в этом же заходе, выравниваем на 3.
5. **Порог** — `MIN_SCORE = 0.2` в `photo-search.ts` подобран под текстовые
   эмбеддинги RouterAI. Для image→image косинус другой, порог пересчитать по
   размеченной сотке пинов.

## Шаги

1. **Экспорт весов (0.5 дня)** — `backend/jobs/ruclip_export.py`:
   `ruclip.load()` → `torch.onnx.export` для `model.visual` и `model.transformer`
   → `onnxruntime.quantization.quantize_dynamic(int8)` → `backend/models/ruclip-b32/`
   (`vision.onnx`, `text.onnx`, `bpe.model`, `preprocess.json`). Скрипт идемпотентен:
   при наличии файлов ничего не скачивает.
2. **Сервис (1 день)** — `backend/ruclip_service.py`, FastAPI на `127.0.0.1:8123`
   (только loopback, наружу не публикуется): `GET /health`,
   `POST /embed_text {texts: []}`, `POST /embed_image` (multipart, ≤ 5 МБ).
   Батчи по 32, `onnxruntime` без torch в рантайме, torch нужен только экспорту.
3. **Адаптер (1 день)** — `EMBED_BACKEND=local` в `src/lib/server/providers/embeddings.ts`
   и `backend/embeddings.py`; публичный интерфейс (`embedTexts`, `embedImage`,
   `embedImageDataUrls`) не меняется. `embeddingsEnabled()` → истина при
   `EMBED_BACKEND=local` или `EMBED_API_KEY`.
4. **Реиндекс (0.5 дня)** — `npm run index` / `python -m backend.jobs index`,
   `EMBEDDING_MODEL.name = "local-ruclip-b32-int8"`. Несовпадение модели или
   размерности в `vectors.json` уже отбрасывает кэш — отдельная миграция не нужна.
5. **Проверка (1–1.5 дня)**
   - Юнит: 50 фиксированных векторов — размерность 512, норма 1, косинус
     «свой пин ↔ своя картинка» > «чужой».
   - Литмус: 100 пинов из ленты — сравнить `quality@5` для трёх пар
     энкодеров (ruCLIP, CLIP int8, routerai-эталон) отдельно для image→image
     и для ru-текста.
   - Латинский запрос: убедиться, что фолбэк на FTS5 срабатывает и не отдаёт мусор.
   - Регрессия ленты: базовые правила выдачи держатся, RSS-обход без ошибок.

## Риски

| Риск | Оценка | Что делаем |
|---|---|---|
| Качество ruCLIP на «эстетических» пинах ниже SigLIP/CLIP | средний | литмус на 100 пинах; image-tower можно заменить на SigLIP-base int8 (90 МБ), оставив text от ruCLIP через линейный адаптер — только если литмус провалится |
| Текст только по-русски, латиница и бренды | высокий | фолбэк на FTS5 + теги, приоритет по алфавиту запроса |
| Новый порог `MIN_SCORE` под image→image | средний | пересчитать на размеченной сотке, не наследовать 0.2 |
| Веса 2022 года, данные до 2021 | низкий | для фотопоиска важнее визуальные классы, чем свежесть |
| Отказ сервиса при старте | — | как сейчас без ключа: векторный поиск выключается, понятный 503, сайт живёт |

## Стоимость и качество

| Показатель | Было (routerai) | Станет (ruCLIP int8) |
|---|---|---|
| Задержка (вектор) | 100–300 мс + сеть | 4–10 мс текст, 15–25 мс картинка |
| Поиск по фото | vision-подпись + эмбеддинг текста | один проход vision-tower, без подписи |
| Русский текст | высокое | высокое (модель обучена на русских парах) |
| Английский текст | высокое | плохо → FTS5 |
| Зависимость | внешний API + оплата | локальная модель, Apache-2.0 |
| Ресурсы | — | 150 МБ на диске, 200–350 МБ RAM |

**Порядок работ:** экспорт весов → сервис → адаптер → реиндекс → литмус.
Литмус обязателен до удаления `EMBED_API_KEY` из конфигов: он решает, остаётся
ли ruCLIP или image-tower меняется на SigLIP.
