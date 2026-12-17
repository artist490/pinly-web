# Локальная текстовая модерация: модели, лицензии, экспорт

Три ONNX-модели на CPU (`onnxruntime`), без сети и ключей. Веса лежат в git в
`backend/models/text-moderation/` (~55 МБ) — свежий clone работает сразу.
Токенизаторы читаются напрямую через `tokenizers` (`tokenizer.json`), без
`transformers` и `torch` в рантайме.

| Каталог | Что | Параметров | Размер | Лицензия upstream |
|---|---|---|---|---|
| `toxicity/` | [`cointegrated/rubert-tiny-toxicity`](https://huggingface.co/cointegrated/rubert-tiny-toxicity), ONNX int8 из [`onnx-community/rubert-tiny-toxicity-ONNX`](https://huggingface.co/onnx-community/rubert-tiny-toxicity-ONNX) | 29M | 11.9 МБ | MIT |
| `spam/` | [`chuykovma/russian-spam-classifier-ru-onnx`](https://huggingface.co/chuykovma/russian-spam-classifier-ru-onnx), rubert-tiny2, dynamic int8 | 29M | 29.4 МБ | **не указана upstream** |
| `url/` | [`CrabInHoney/urlbert-tiny-v6`](https://huggingface.co/CrabInHoney/urlbert-tiny-v6) + голова `heads/ealvaradob_phishing_dataset`, ONNX-экспорт | 2.03M + 0.4M голова | 9.9 МБ | Apache-2.0 |

## Что делает каждая

* **toxicity** — мультиметки `non-toxic / insult / obscenity / threat / dangerous`
  (sigmoid). Итог `toxic = 1 - p(non-toxic) * (1 - p(dangerous))` — формула из
  карточки модели. Нормальные заголовки дают 0.01–0.09, мат/оскорбления — 1.0.
  Отдельная метка `obscenity` на мате срабатывает нестабильно (`ебать` — 0.8,
  чаще всё уходит в `insult`), поэтому фильтр «только мат» строится по
  агрегату `toxic`, а не по одной метке.
* **spam** — бинарный `ham/spam` (softmax). На проверочных примерах спам
  0.87–1.00, нормальные сообщения ≤0.15. Лицензия upstream не заявлена:
  для публичного коммерческого продукта это риск, при необходимости модель
  меняется на MIT-альтернативу (`vsem-azamat/rubert-tiny-spam-classifier`,
  но на наших примерах она слабее) или на собственный файнтюн
  `cointegrated/rubert-tiny2` на датасете `alt-gnome/telegram-spam`.
* **url** — `legitimate/phishing` по строке URL (softmax). Обучена на
  англоязычных URL-датасетах, но структура ссылки от языка не зависит.
  Кириллические домены перед подачей переводятся в punycode
  (`normalize.normalize_url`): `сбербанк-онлайн.рф` → `xn----...`, после чего
  модель видит обычный фишинговый паттерн (0.97–0.99). Без нормализации
  кириллический домен пропускался (0.10).
  Модель сама по себе даёт ложные срабатывания на легитимных ссылках
  (`dzen.ru`, `disk.yandex.ru`, `i.pinimg.com`, `youtu.be`, `сбербанк.рф` — до
  0.98), поэтому фишинг засчитывается только при совпадении модели и
  структурного признака (`normalize.suspicious_reasons`: IP вместо домена,
  подмена бренда, цифры в домене, короткая ссылка, рискованный TLD, слова
  в пути), а известные площадки (`normalize.TRUSTED_HOSTS`) до модели не
  доходят. На проверочном наборе 38 легитимных ссылок — 0 ложных, 15
  фишинговых — все пойманы.

## Доменное слово «пин»

В обучающих RU-датасетах токсичности «пин» — сленговое сокращение оскорбления:
`rubert-tiny-toxicity`, `chgk13/tiny_russian_toxic_bert` и
`BunnyNoBugs/rubert-tiny2-russe-toxicity` одинаково дают toxic 0.86–0.99 на
безобидном «Скрываемый пин». Для Pinly это доменное слово, поэтому перед
классификатором токсичности формы «пин/пины/пинборд…» заменяются нейтральным
«изображение» (`normalize.mask_domain_terms`). Настоящие оскорбления рядом с
«пин» («Скрываемый пин, иди нахуй») по-прежнему ловятся.

## Экспорт `url/model.onnx`

Готового ONNX у urlbert-tiny-v6 нет: экспортировали один раз на машине с
`torch` + `transformers` (в рантайме проекта не нужны):

1. `CrabInHoney/urlbert-tiny-v6` → `AutoModel` (ModernBertModel, 7.76 МБ fp32)
   + голова `heads/ealvaradob_phishing_dataset/model.safetensors` (1.5 МБ).
   Голова — `LayerNorm → Linear(512→256) → GELU → ... → Linear(256→2)` над
   конкатенацией `[CLS, mean]`; код `modeling_smart_head.py` из репозитория
   воспроизведён вручную (без `trust_remote_code`).
2. `torch.onnx.export(..., opset_version=17, dynamo=False)` с динамическими
   осями `batch/seq` → `urlbert_tiny_v6_phishing.onnx` 9.9 МБ.
3. Токенизатор — `tokenizer.json` из репозитория (класс `TokenizersBackend` из
   transformers 5.x; в проекте читается через `tokenizers.Tokenizer.from_file`).

Проверка: ONNX и torch дают одинаковый порядок классов на тестовых URL
(разница вероятностей ≤0.07), `сбербанк.рф` в punycode — 0.99, легитимные
домены — 0.01–0.21.

## Пороги и настройки

Читаются из env на каждый вызов (`backend/local_text_moderation/__init__.py`):

* `TEXT_TOXIC_THRESHOLD` — 0.75
* `TEXT_SPAM_THRESHOLD` — 0.80
* `TEXT_PHISHING_THRESHOLD` — 0.50
* `TEXT_MODERATION_MODELS_DIR` — подменить каталог весов (тесты/второй стенд)
* `TEXT_MODERATION_THREADS` — потоки onnxruntime (по умолчанию ≤4)

Без весов модуль мягко выключен: пайплайн пина помечает шаг `moderation_text`
как `skipped`, комментарии не фильтруются. Совет: при обновлении любой модели
сменить `config.json` и перепроверить примеры в `backend/tests/test_text_moderation.py`.
