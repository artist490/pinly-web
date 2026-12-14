# Экспорт int8-ONNX для локальной модерации

У `unitary/unbiased-nsfw-classifier` **нет готового ONNX-билда** — на рантайме
проекта (onnxruntime, без torch) нужно один раз экспортировать int8-ONNX на
машине с доступом к Hugging Face и torch. В песочнице агента HF отдаёт 401 и
torch не установлен — поэтому вес здесь не создаётся, модуль ждёт файл руками.

## 1. Скачать и экспортировать (на вашей машине)

```bash
pip install torch transformers optimum[onnxruntime]
python - <<'PY'
from optimum.onnxruntime import ORTModelForImageClassification
from transformers import AutoImageProcessor

repo = "unitary/unbiased-nsfw-classifier"
out = "moderation_int8.onnx"

processor = AutoImageProcessor.from_pretrained(repo)
model = ORTModelForImageClassification.from_pretrained(
    repo,
    export=True,
    optimize="O1",          # int8-квантизация операторами ORT
)
model.save_pretrained(out)
processor.save_pretrained(out)
print("экспортировано в", out)
PY
```

Официального ONNX у репозитория нет, поэтому `save_pretrained` пишет
`model.onnx` + `config.json` + `preprocessor_config.json` внутри каталога `out`.
Файл int8 ViT-base ≈ 85–110 МБ — в бюджете 100–300 МБ.

## 2. Положить в проект

```bash
# из корня pinly-web
cp -r moderation_int8.onnx backend/models/moderation/
# в каталоге должны остаться ровно три файла:
#   config.json  preprocessor_config.json  moderation_int8.onnx

# или переопределить каталог (тесты/второй стенд):
# export MODERATION_MODELS_DIR=/путь/к/каталогу
```

Имена фиксированы в `backend/local_moderation/weights.py` (`CONFIG`,
`PREPROCESSOR`, `WEIGHTS`). `config.json`/`preprocessor_config.json` можно
скачать и без torch: `python -m backend.local_moderation download`.

## 3. Проверить

```bash
python -m backend.local_moderation status            # enabled: True
python -m backend.local_moderation classify photo.jpg
```

## 4. Как подключено

`backend/autoreview.py` вызывает `local_moderation.classify_image_bytes` для
обложки пина **до** nemotron: если NSFW-вероятность >= порога
(`LOCAL_MODERATION_THRESHOLD`, по умолчанию 0.5) — пин мягко скрывается
(`pins.is_hidden`) и в очередь `/api/admin/reports` падает жалоба с
`auto_review=1`, reason=`offensive`, detail=`локальная модерация: nsfw=…`.
Без весов (или при ошибке инференса) поведение прежнее: nemotron, если ключ
`CROWLLM_API_KEY` задан, иначе никакой авто-модерации. Публикация не падает.

Классификатор бинарный (sfw/nsfw) и читает только картинку — spam/copyright
остаются на nemotron. Текст пина он не видит.

## Лицензия

`unitary/unbiased-nsfw-classifier` — Apache-2.0, коммерческое использование
разрешено (в отличие от MobileCLIP, см. docs/ruclip-plan.md).
