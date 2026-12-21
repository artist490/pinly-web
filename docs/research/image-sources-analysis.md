# Новые источники картинок для Pinly — анализ и проверка (20.12.2026)

Проверка велась с этой машины (российский IP): у API — реальный HTTP-ответ JSON,
у картинок — фактическая загрузка файла и сигнатура JPEG (`FFD8FF…`), а не только
код ответа. Учитывались: отсутствие ключа или бесплатный ключ, лицензия,
хост CDN для allowlist `/api/img`, тематика для ленты Pinly.

Уже используются: Openverse, The Met, Cleveland, Wikimedia Commons, TheMealDB,
xkcd, Wallhaven, Lorem Picsum (моки через weserv).

## Рекомендуемые новые источники

### 1. Wellcome Collection — музей медицины, науки и иллюстраций

| Параметр | Значение |
| --- | --- |
| API | `https://api.wellcomecollection.org/catalogue/v2/images?query=<q>&pageSize=<n>&page=<p>` |
| Ключ | не нужен |
| Картинка | `https://iiif.wellcomecollection.org/image/<id>/full/600,/0/default.jpg` (IIIF, можно заказывать размер) |
| Хост для allowlist | `iiif.wellcomecollection.org` |
| Лицензия | у каждого изображения своя в `locations[].license` (`pdm`, `cc-by`, …) — фильтровать и показывать |
| Проверка | API: HTTP 200, JSON 2,7 КБ за ~1,1 с; картинка `L0016049`: HTTP 200, 102 КБ, JPEG, `FFD8FFE1` |
| Тематика | ботаника, медицина, история науки, плакаты, иллюстрации — хорошо для «Искусство», «Идеи», «Природа» |

### 2. WordPress Photo Directory — общие бесплатные фото (CC0)

| Параметр | Значение |
| --- | --- |
| API | `https://wordpress.org/photos/wp-json/wp/v2/photos?per_page=20&page=1` (есть `search`, `photo-categories`, `photo-tags`) |
| Ключ | не нужен |
| Картинка | поле `photo-thumbnail-url`, хост `pd.w.org` (и полные размеры там же) |
| Хост для allowlist | `pd.w.org` |
| Лицензия | все фото CC0, атрибуция не требуется (условия: wordpress.org/photos/license) |
| Проверка | API: HTTP 200, JSON 5,5 КБ за ~0,9 с; картинка `pd.w.org/...jpeg`: HTTP 200, 7 КБ (превью), JPEG, `FFD8FFE0` |
| Тематика | общие темы: природа, еда, интерьер, путешествия; ~48 тыс. фото |

### 3. NASA images — космос

| Параметр | Значение |
| --- | --- |
| API | `https://images-api.nasa.gov/search?q=<q>&media_type=image&page_size=20` (пагинация `page`) |
| Ключ | не нужен |
| Картинка | `collection.json` у элемента содержит массив URL `…~medium.jpg`, `…~small.jpg`, `…~orig.jpg`; хост `images-assets.nasa.gov` |
| Хост для allowlist | `images-assets.nasa.gov` |
| Лицензия | public domain, NASA |
| Проверка | API: HTTP 200 за ~0,6 с; `PIA14417~medium.jpg`: HTTP 200, 161 КБ, JPEG, `FFD8FFE0` |
| Тематика | «Космос», «Наука» — отличный отдельный источник |

### 4. iNaturalist — природа и животные (с фильтром прав!)

| Параметр | Значение |
| --- | --- |
| API | `https://api.inaturalist.org/v1/observations?photos=true&per_page=20&page=1&license_code=cc0,cc-by` |
| Ключ | не нужен |
| Картинка | `photos[].url`, заменить `square` на `large`; хост `inaturalist-open-data.s3.amazonaws.com` |
| Хост для allowlist | `inaturalist-open-data.s3.amazonaws.com` |
| Лицензия | у каждого фото своя `photos[].license_code` (CC0 / CC-BY / CC-BY-SA / CC-BY-NC…). **Фильтр по observation недостаточен**: в проверке фото всё равно пришло с `cc-by-nc` — нужно фильтровать каждое фото в коде. |
| Проверка | API: HTTP 200, 20,8 КБ за ~2,5 с; `…/large.jpg`: HTTP 200, 226 КБ, JPEG, `FFD8FFE0` |
| Тематика | «Природа», «Животные» |

## Проверено, но пока не подключать

| Источник | Результат с этой машины | Примечание |
| --- | --- | --- |
| Smithsonian Open Access | API с `DEMO_KEY`: HTTP 403 | нужен собственный бесплатный ключ; ранее работал по документации проекта |
| Art Institute of Chicago | API: HTTP 403 (Cloudflare) | CDN картинок тоже под челленджем |
| Europeana | таймаут (`api2demo`) | нужен ключ/другой запрос |
| Rijksmuseum | HTTP 410 | демо-ключ не работает |
| DPLA | HTTP 405 | нужен ключ |
| NASA APOD | HTTP 403 с `DEMO_KEY` | нужен ключ; NASA images выше — без ключа |
| Pixabay / Unsplash / Pexels | без ключа: таймаут / таймаут / ошибка | по документации проекта API достигаются с бесплатным ключом |
| Library of Congress | бот-защита (ранее) | |
| Dog CEO API | API 200, `images.dog.ceo` 200, 8 КБ JPEG | права на фото не подтверждены явной лицензией — проверять отдельно |
| TheCatAPI | API 200, `cdn2.thecatapi.com` 200, 180 КБ JPEG | условия использования фото требуют проверки |
| GBIF | API 200, но медиа-хост `data.nhm.ac.uk` дал 403 | много чужих хостов, сложно с allowlist |
| Internet Archive | API 200, `archive.org/download/...` 200, 7,5 КБ JPEG | лицензия у каждого предмета своя, нужен фильтр `licenseurl` и ручная модерация |
| Openclipart / Foodish / ArtUK | таймаут / таймаут / 403 | |
| Iconify | API 200 | это SVG-иконки, не фото — вне задачи |

## Что проверить у действующих источников

- **Met:** `/public/collection/v1.1/search` отвечает (200, `total: 34770`), старый
  `/v1/search` отключён с 01.10.2026; `images.metmuseum.org` грузится (2,3 МБ JPEG).
- **Cleveland:** API 200, `openaccess-cdn.clevelandart.org/...web.jpg` — 680 КБ JPEG.
- **Openverse:** API 200; картинка идёт с `live.staticflickr.com` (200, 164 КБ JPEG).
  В запросе до сих пор нет фильтра лицензий (`by-nc`, `by-nd`) — закрыть отдельно.

## План подключения (по образцу существующих провайдеров)

1. `src/lib/server/providers/wellcome.ts`, `wordpress-photos.ts`, `nasa.ts` (и `inaturalist.ts`):
   - модуль с `cached(...)` и таймаутом 3–4 с, возвращает `Pin[]` (поля `id`, `title`, `category`, `tags`, `author`, `width`, `height`, `seed`, `sourceUrl`, `pageUrl`, `license`, `provider`);
   - префиксы id: `wel-`, `wp-photo-` (не `wp`, чтобы не путать), `nasa-`, `inat-`;
   - добавить в `DETAIL_LOADERS` и в `categoryExtras` в `src/lib/server/feed.ts`.
2. Allowlist `src/lib/server/img-proxy.ts`:
   - `iiif.wellcomecollection.org`, `pd.w.org`, `images-assets.nasa.gov`, `inaturalist-open-data.s3.amazonaws.com`.
3. Ответственность и право: в Wellcome/iNaturalist отбрасывать всё, кроме `pdm`/`cc0`/`cc-by`/`cc-by-sa`;
   для NASA — `public domain`; WordPress Photo Directory — CC0.
4. Документы: дописать источники в `docs/content-sources-ru.md` и `docs/content-licensing.md`.
5. Проверка после интеграции: `npm run typecheck`, `npm run lint`, `npm run build`,
   затем ручная проверка первых карточек каждой категории и `npm run warm`.
