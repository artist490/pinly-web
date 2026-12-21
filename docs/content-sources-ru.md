# Источники картинок, доступные с российского IP

## Добавлено 20.12.2026 (все без ключа, проверены с этой машины)

| Источник | API | Картинки | Лицензия | Где в коде |
|---|---|---|---|---|
| **Wellcome Collection** | `api.wellcomecollection.org/catalogue/v2/images` | IIIF `iiif.wellcomecollection.org/image/<id>/full/800,/0/default.jpg` (102 КБ JPEG) | у каждого изображения своя: берём только `pdm`, `cc0`, `cc-by`, `cc-by-sa` | `providers/wellcome.ts`, категории «Искусство», «Архитектура», «Мода» |
| **WordPress Photo Directory** | `wordpress.org/photos/wp-json/wp/v2/photos` | `pd.w.org/...` (вариант `-1024x…`, 44 КБ JPEG) | CC0 | `providers/wordpress-photos.ts`, остальные категории и общая лента |
| **NASA images** | `images-api.nasa.gov/search` | `images-assets.nasa.gov/...~medium.jpg` (161 КБ JPEG) | public domain (NASA) | `providers/nasa.ts`, новая категория «Космос» |
| **iNaturalist** | `api.inaturalist.org/v1/observations` | `inaturalist-open-data.s3.amazonaws.com/.../large.jpg` (226 КБ JPEG) | у каждого фото своя (`license_code`), берём только `cc0`, `cc-by`, `cc-by-sa` | `providers/inaturalist.ts`, категория «Природа» |

Исправлено: Met переведён на `/public/collection/v1.1/search` (v1 отключён
01.10.2026); Openverse получил фильтр лицензий `license=by,by-sa,cc0,pdm`
(старые NC/ND ответы из кеша больше не используются — ключ кеша сменён);
`/api/img` представляется User-Agent’ом; подпись лицензии не дублирует «CC»
для «CC0» и «Public domain».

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
