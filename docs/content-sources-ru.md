# Источники картинок, доступные с российского IP

Проверено запросами с этой машины (декабрь 2026): у API проверялся ответ,
у CDN — реальная загрузка файла и сигнатура JPEG (`ffd8ff`), а не только код ответа.

## Годятся

| Источник | API | Картинки | Лицензия | Ключ |
|---|---|---|---|---|
| **Wikimedia Commons** | ✓ JSON | ✓ 6,4 МБ JPEG | свободные (BY/BY-SA — атрибуция) | нет |
| **The Met** | ✓ только `/v1.1/search` | ✓ 8,3 МБ JPEG | CC0 | нет |
| **Cleveland** | ✓ JSON | ✓ 135 КБ JPEG | CC0 при `share_license_status="CC0"` | нет |
| **Smithsonian Open Access** | ✓ 200, `rows[]` | ✓ 1,1 МБ | CC0 | бесплатный (`DEMO_KEY` для теста) |
| **NASA images** | ✓ JSON | ✓ | public domain | нет |
| **Europeana** | ✓ 900 410 результатов | ✓ | смесь, нужен фильтр rights | бесплатный (`api2demo` для теста) |
| **Openverse** | ✓ (нужен `Accept: application/json`) | ✓ | `cc0`, `pdm`, `by`, `by-sa` + **`by-nc`, `by-nd`** | опционален |
| **Pixabay** | ✓ отвечает 400 на пустой ключ | ✓ | Pixabay License | бесплатный |
| **Pexels** | ✓ 401 без ключа | ✓ | Pexels License | бесплатный |
| **Unsplash** | ✓ 401 без ключа | ✓ | Unsplash License | бесплатный |
| **Lorem Picsum** | ✓ JSON | ✓ | изображения Unsplash | нет |

## Не годятся или условно

| Источник | Что вышло |
|---|---|
| **The Met `/v1/search`** | **Отключён 2026-10-01.** Отвечает JSON с полем `replacement: /public/collection/v1.1/search` |
| **Library of Congress** (`www.loc.gov`) | Страница «Performing security verification» — бот-защита, JSON не отдаёт |
| **Rijksmuseum** | Запрос не вернул тело (ключ демо-уровня не подошёл либо хост режет) |
| **Art Institute of Chicago** | API ✓ (`api.artic.edu`), но CDN картинок `www.artic.edu/iiif/...` отвечает Cloudflare-челленджем «Just a moment…» |

## Что это значит для Pinly

1. **Провайдер Met сломан прямо сейчас.** `src/lib/server/providers/met.ts` ходит на
   `/public/collection/v1` — там поиск отключён с 1 октября. Сайт молча уходит
   в fallback на моки. Замена: `/public/collection/v1.1/search?q=…&limit=…&offset=…`
   (пагинация вместо «все ID одним ответом»).

2. **Самые безопасные по правам и доступные с RU IP:** Smithsonian (CC0),
   NASA (public domain), Met (CC0), Cleveland (CC0). Все — без ключа, кроме
   Smithsonian (бесплатный).

3. **Стоки доступны** (Pixabay, Pexels, Unsplash отвечают, а не блокируют),
   нужен только бесплатный ключ. Лицензии у них разрешают использование,
   но требуют своих условий по атрибуции — читать перед подключением.

4. **Art Institute** — API подключать можно, картинки под вопросом из-за
   Cloudflare. Если брать, то с ретраями и проверкой `Content-Type: image/*`.

5. **Openverse** доступен, но требует заголовок `Accept: application/json`,
   иначе отдаёт HTML-страницу DRF. Плюс обязательный фильтр лицензий
   (см. `docs/content-licensing.md`).

## Мелочь для скриптов

`obscura` печатает и прогресс, и тело ответа в **stderr**: `--dump text` в файл
даёт пустоту, если перенаправлять только stdout. Рабочий шаблон:

```bash
obscura fetch "$URL" --dump text 2>&1 | grep -vE "^(Fetching|Page loaded)" > out.json
```
