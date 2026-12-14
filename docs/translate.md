# Локальный переводчик ru↔en (OPUS-MT-tiny)

Зачем: внешние источники (Openverse, Wikimedia Commons, Cleveland, Met) —
англоязычные API, и русский запрос уходит к ним как есть, почти всегда впустую.
Локальный перевод запроса перед походом наружу поднимает качество внешней
выдачи («торт» → `Cake` → 20 пинов с Openverse вместо пустоты).

## Модели

| Направление | Репозиторий | Параметры | Лицензия |
|---|---|---|---|
| ru→en | `Helsinki-NLP/opus-mt_tiny_rus-eng` | 25.4M | Apache-2.0 |
| en→ru | `Helsinki-NLP/opus-mt_tiny_eng-rus` | 25.4M | Apache-2.0 |

Marian односторонний по конструкции: одна двунаправленная модель этой пары
начинается с M2M100-418M (~420 МБ int8), то есть в 8 раз тяжелее обеих
tiny-моделей вместе. Поэтому «единая модель» — это единый эндпоинт над двумя
графами (~54 МБ каждый в int8), а не склейка весов.

Веса в git: `backend/models/translate/{ru-en,en-ru}/` — int8-ONNX
(`encoder_model_int8.onnx` 14 МБ, `decoder_model_int8.onnx` и
`decoder_with_past_model_int8.onnx` по 18 МБ) + `source.spm`, `target.spm`,
`vocab.json`. Свежий clone работает без скачивания.

## Как это работает

- Рантайм — onnxruntime + sentencepiece (см. `backend/translate/tokenizer.py`):
  transformers и torch в рантайме не нужны (Marian не имеет fast-токенизатора,
  а токенизация — это piece'ы spm через vocab.json, сверено с AutoTokenizer
  строка в строку).
- Генерация — свой жадный цикл с KV-кэшем (`backend/translate/runtime.py`):
  encoder → decoder (первый шаг, без past) → decoder_with_past (дальше).
  Вывод сверен с HF `generate` токен в токен. После прогрева 12–70 мс.
- Экспорт с нуля: `python -m backend.translate.export` — качает исходники,
  экспортирует optimum-ом, квантует в int8 (в каталоге с ASCII-путём:
  onnxruntime не пишет промежуточные файлы на кириллице).

## API (только loopback, как /api/embeddings)

```
POST /api/translate {"text": "уютная спальня", "target": "en"}
     → {"translated": "Cozy bedroom"}
POST /api/translate {"text": "…", "roundtrip": true}
     → {"translated": "…", "roundtripCosine": 0.97}
```

Направление определяется по письменности текста, `target` перекрывает.
`roundtripCosine` — косинус оригинала и обратного перевода по ruCLIP: это
**гейт надёжности**, а не «улучшатель» (итерации круга только теряют детали).
feed шлёт запрос наружу в переводе только при косинусе ≥
`TRANSLATE_MIN_COSINE` (0.75): сомнительный перевод внешнему API хуже, чем
его отсутствие.

## Интеграция в поиск (src/lib/server/feed.ts)

- Кириллический запрос: перед Openverse/Commons переводится на английский,
  если прошёл гейт; `fetchUserPins` ищет по оригиналу.
- Латинский запрос: в смысловой поиск (ruCLIP понимает только русский) идёт
  и перевод на русский, и самодельный транслит — бесплатная страховка.
- Кэш: перевод запроса кэшируется в `cached()` — повторный поиск бесплатен.
