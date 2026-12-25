# Офлайн-OCR (TrOCR-small-printed)

Опциональный шаг распознавания текста на картинках без сети и платных API.
Модуль — `backend/local_ocr/`, по образцу `backend/translate` и
`backend/local_embed`: ленивая загрузка ONNX-графов, int8, CPU,
`enabled()` / `status()` / `read_text()`.

## Модель и лицензия

| Параметр | Значение |
|---|---|
| Модель | `microsoft/trocr-small-printed` |
| Архитектура | VisionEncoderDecoder: ViT-энкодер (DeiT-small, вход 384×384) + RoBERTa-декодер (d_model 256, vocab 64k) |
| Параметры | ~62M |
| Лицензия | MIT — по лицензии исходного репозитория `microsoft/unilm` (TrOCR); в карточке HF отдельного поля `license` нет, при коммерческом использовании сверьтесь с первоисточником |
| Рантайм | `onnxruntime`, `numpy`, `pillow`, `tokenizers` (без torch/transformers) |
| Веса | в git не входят; каталог `backend/models/ocr` (override `OCR_MODELS_DIR`) |

Модель обучена на **строках печатного текста** (SROIE), а не на страницах.

## Публичный API

```python
from backend import local_ocr

local_ocr.enabled()                          # bool: графы, tokenizer.json и конфиги на месте
local_ocr.status()                           # dict: enabled, model, runtime, folder, loaded, files
local_ocr.read_text(image_bytes, max_length=48)  # строка; "" при пустых/битых байтах и без весов
```

- Нет весов → `enabled() == False`, `read_text()` возвращает `""`, шаг в
  конвейере пропускается (graceful disable).
- Пустые или не-картиночные байты → `""`; ошибка самого инференса
  (битый граф, сбой onnxruntime) пробрасывается наружу.
- Имена входов/выходов графов берутся из `sess.get_inputs()/get_outputs()`,
  а не захардкожены; подхватываются и `decoder_with_past_model`, если он есть.

## Как включить / экспортировать

Веса в репозитории отсутствуют. Чтобы включить OCR, один раз экспортируйте
их из HF в dev-окружении (нужны сеть, `torch`, `transformers`,
`optimum[onnxruntime]`, `onnx`, `sentencepiece`):

```powershell
pip install torch transformers "optimum[onnxruntime]" onnx onnxruntime sentencepiece
python -m backend.local_ocr.export_onnx
```

Скрипт:

1. качает `microsoft/trocr-small-printed` (≈246 МБ в fp32) через HF;
2. экспортирует `encoder_model.onnx` + `decoder_model.onnx` (и
   `decoder_with_past_model.onnx`, если optimum его создаст);
3. квантует графы в int8 (`QInt8`) во временном каталоге с ASCII-путём —
   onnxruntime не любит кириллицу в пути к промежуточным файлам;
4. кладёт в `backend/models/ocr`: `*_int8.onnx`, `tokenizer.json` (быстрый
   XLM-R BPE, получается из медленного spm), `config.json`,
   `generation_config.json`, `preprocessor_config.json`.

Экспорт небыстрый (загрузка ~250 МБ + трассировка + кванту): закладывайте
несколько минут и запускайте его вручную, не в CI. Если экспорт не удался —
модуль остаётся штатно выключенным, тесты без весов проходят.

Альтернатива: скачать готовые ONNX-веса из внешнего репозитория и положить
в `backend/models/ocr` файлы с теми же именами
(`encoder_model_int8.onnx`, `decoder_model_int8.onnx`, `tokenizer.json`,
`config.json`, `preprocessor_config.json`), либо указать другой каталог
переменной `OCR_MODELS_DIR`.

Проверка после экспорта:

```powershell
python -m pytest backend/tests/test_local_ocr.py -q
```

Без весов тесты инференса помечаются `skipif`, а тесты graceful disable,
препроцессинга и генерации на фейковых сессиях работают всегда.

## Устройство

- `weights.py` — `models_dir()`, `graph_path()`, `status()`, `present()`,
  `preprocessor_config()` / `generation_config()` с фоллбэками, скачивание
  исходников для экспорта.
- `tokenizer.py` — `TrocrTokenizer` поверх `tokenizer.json`
  (`tokenizers.Tokenizer`), отбрасывает pad/eos/bos.
- `runtime.py` — препроцессинг (RGB → resize до `size` из
  `preprocessor_config.json` (384) → нормализация mean/std (0.5/0.5) →
  NCHW float32), жадная генерация `max_length` (по умолчанию 48), стоп по
  `eos`. Потоки ORT: `OCR_THREADS` (по умолчанию до 4).
- `export_onnx.py` — разовый экспорт (см. выше).

## Ограничения

- **Одна строка текста.** Trocr-small-printed обучен на вырезанных строках
  документов, а не на страницах и не на сложной вёрстке. Длинный текст
  (описание, скриншот чата, мем с несколькими строками) распознаётся
  частично или сливается в одну строку. Если нужно больше — режьте картинку
  на строки/блоки (по горизонтальным проекциям тёмных пикселей или по
  границам строк) и вызывайте `read_text()` на каждый фрагмент.
- **Размер и контраст текста.** На мемах и скриншотах качество сильно зависит
  от кегля: мелкий текст после resize до 384×384 теряет детали. Крупный
  контрастный печатный текст распознаётся хорошо, декоративные/рукописные
  шрифты — плохо (для рукописи нужна отдельная модель).
- **Язык.** Модель многоязычная (XLM-R), но обучена на английских документах;
  кириллица и смешанные строки могут ошибаться — проверяйте на своих данных.
- **Скорость.** Жадная генерация без KV-кэша (если экспорт не отдал
  `decoder_with_past_model`) — до 48 шагов декодера на строку; на CPU это
  заметно медленнее подсчёта эмбеддингов, поэтому OCR — только опциональный
  шаг, а не массовая операция.
- **Точность.** Это черновое распознавание для тегов/подсказок, а не OCR для
  юридически значимых документов.
