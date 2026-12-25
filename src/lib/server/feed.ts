// Серверный слой ленты: внешние источники как основной контент, моки как
// fallback. Используется и серверными страницами (SSR), и маршрутом /api/feed.
// При сессии пользователя первые ~80% страницы подбираются по вектору вкуса
// (лайки + сохранения), остальное — обычная ротация категорий.

import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { cache } from "react";
import { PINS } from "@/data/mock-pins";
import type { Pin } from "@/lib/pin";
import { trimFeedPage, type FeedPage } from "@/lib/feed-page";
import { getOpenversePin, getOpenverseRelated, searchOpenverse } from "@/lib/server/providers/openverse";
import { commonsPins, getCommonsPin } from "@/lib/server/providers/commons";
import { clevelandPins, getClevelandPin } from "@/lib/server/providers/cleveland";
import { getMealPin, mealdbPins } from "@/lib/server/providers/mealdb";
import { getMetPin, metPins } from "@/lib/server/providers/met";
import { getWallhavenPin, wallhavenPins } from "@/lib/server/providers/wallhaven";
import { getXkcdPin, xkcdPins } from "@/lib/server/providers/xkcd";
import { getNasaPin, nasaPins } from "@/lib/server/providers/nasa";
import { getWellcomePin, wellcomePins } from "@/lib/server/providers/wellcome";
import { getWordpressPhotoPin, wordpressPhotoPins } from "@/lib/server/providers/wordpress-photos";
import { getInaturalistPin, inaturalistPins } from "@/lib/server/providers/inaturalist";
import { embedTexts, embeddingsEnabled } from "@/lib/server/providers/embeddings";
import { loadStore, searchVectors } from "@/lib/server/vector-store";
import { MEME_QUERIES, queriesFor } from "@/lib/server/queries";
import { BACKEND_URL, backendJson } from "@/lib/server/backend";

export { SESSION_COOKIE } from "@/lib/server/backend";
export type { FeedPage };

const PAGE_SIZE = 20;

// Общий бюджет сборки страницы: внешние источники не должны держать ответ
// дольше этого времени. Не успели — отдаём то, что есть, а внешние данные
// подтянутся из кеша провайдеров на следующем заходе.
const FEED_DEADLINE_MS = Number(process.env.FEED_DEADLINE_MS ?? 1500);

function withDeadline<T>(task: Promise<T>, fallback: T, ms = FEED_DEADLINE_MS): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<T>((resolve) => {
    timer = setTimeout(() => resolve(fallback), ms);
  });
  return Promise.race([
    task.catch(() => fallback),
    deadline,
  ]).finally(() => {
    if (timer) clearTimeout(timer);
  });
}

// ── Источники по префиксу id ────────────────────────────────────────────
// Префикс id пина = кто его выдал (ov-, met-, cle-, wc-, meal-), свои
// загрузки — up-. Деталь и похожие просим у владельца id.
const UPLOAD_SOURCE = "up";

type DetailLoader = (numericId: string) => Promise<Pin | undefined>;

const DETAIL_LOADERS: Record<string, DetailLoader> = {
  ov: getOpenversePin,
  met: getMetPin,
  cle: getClevelandPin,
  wc: getCommonsPin,
  meal: getMealPin,
  wh: getWallhavenPin,
  xkcd: getXkcdPin,
  wel: getWellcomePin,
  wpp: getWordpressPhotoPin,
  nasa: getNasaPin,
  inat: getInaturalistPin,
};

function splitId(id: string): { source: string; rest: string } {
  const dash = id.indexOf("-");
  return dash < 0
    ? { source: "", rest: id }
    : { source: id.slice(0, dash), rest: id.slice(dash + 1) };
}

// ── Пины пользователей (backend/pins.py) ────────────────────────────────
// Node подтягивает их для SSR-ленты и страниц пинов; бэкенд недоступен —
// сайт работает как раньше, только без своих пинов.
async function fetchUserPins(opts: {
  category?: string;
  q?: string;
  limit?: number;
}): Promise<Pin[]> {
  const params = new URLSearchParams();
  if (opts.category) params.set("category", opts.category);
  if (opts.q) params.set("q", opts.q);
  if (opts.limit) params.set("limit", String(opts.limit));
  const data = await backendJson<{ pins: Pin[] }>(`/api/user-pins?${params}`, { timeoutMs: 2500 });
  return data?.pins ?? [];
}

// Свои пины — наверх страницы, добор из основного источника.
// Группа с подписью: почему пин показан. Подпись едет в карточку — доверие
// к ленте (план расширения, A5): подборка по вектору вкуса молчала о причине.
type FeedGroup = { pins: Pin[]; reason: string };

function mergeGroups(groups: FeedGroup[], limit = PAGE_SIZE): Pin[] {
  const seen = new Set<string>();
  const out: Pin[] = [];
  for (const group of groups) {
    for (const pin of group.pins) {
      if (seen.has(pin.id)) continue;
      seen.add(pin.id);
      out.push({ ...pin, reason: group.reason });
      if (out.length === limit) return out;
    }
  }
  return out;
}

// ── Дополнительные источники (музеи, Wikimedia Commons, рецепты) ────────
// У каждой категории свой профиль источников; всё без ключей и доступно
// из РФ, недоступность источника = пустой вклад. Курсор листает выдачу.
const MUSEUM_TERMS: Record<string, { met: string; cleveland: string; wellcome?: string }> = {
  Искусство: { met: "painting", cleveland: "painting", wellcome: "botanical illustration" },
  Архитектура: { met: "architecture", cleveland: "architecture", wellcome: "architecture" },
  Мода: { met: "costume", cleveland: "dress", wellcome: "fashion illustration" },
};

// Темы WordPress Photo Directory (CC0) для категорий без музеев.
const WORDPRESS_TERMS: Record<string, string> = {
  Интерьер: "interior",
  Путешествия: "travel",
  Мода: "fashion",
  Рукоделие: "handmade",
  Фитнес: "fitness",
  "Книги и рабочее место": "books",
};

// Таксоны iNaturalist для категории «Природа»: листаются по кругу курсором.
const NATURE_TAXA = ["Aves", "Mammalia", "Insecta", "Plantae"];

// Категории с собственными живыми источниками — из них собирается подстраховка
// общей ленты, когда Openverse не ответил. Порядок задаёт ротацию по курсорам.
// «Природу» и «Космос» сюда не берём: iNaturalist и NASA на холодном кэше
// отвечают дольше бюджета страницы (и часть фото iNaturalist не проходит
// лицензионный фильтр), из-за чего страница выходила пустой; в своих
// категориях эти источники остаются.
const FALLBACK_CATEGORIES = [
  "Обои",
  "Мемы",
  "Рецепты",
  "Интерьер",
  "Искусство",
  "Архитектура",
  "Мода",
  "Путешествия",
  "Рукоделие",
  "Фитнес",
  "Книги и рабочее место",
];

// Подстраховка общей ленты без Openverse: на каждом курсоре — следующая
// категория из списка; внутри категории курсор перебирает её запросы, а
// страница источника растёт только после полного круга запросов.
async function fallbackCategoryExtras(cursor: number): Promise<Pin[]> {
  const cat = FALLBACK_CATEGORIES[cursor % FALLBACK_CATEGORIES.length];
  const round = Math.floor(cursor / FALLBACK_CATEGORIES.length);
  const page = Math.floor(round / queriesFor(cat).length) + 1;
  return categoryExtras(cat, round, page);
}

async function categoryExtras(category: string | undefined, cursor: number, page: number): Promise<Pin[]> {
  // page — тот же номер страницы, что и у Openverse: курсор перебирает
  // запросы ротации (queries[cursor % queries.length]), и только пройдя весь
  // круг, переходит к следующей странице каждого запроса. Раньше здесь стояло
  // cursor + 1, и резервные источники запрашивали 11-ю страницу уже на 10-м
  // курсоре — почти всегда пустую, из-за чего лента обрывалась без Openverse.
  try {
    if (category === "Рецепты") return await mealdbPins(page, 8);

    // Мемы: свободные мемы из Commons плюс комиксы xkcd. Два источника, потому
    // что по отдельности каждый быстро выдыхается — мемов в Commons немного,
    // а xkcd даёт по одному кадру на страницу.
    if (category === "Мемы") {
      const query = MEME_QUERIES[cursor % MEME_QUERIES.length];
      const [meme, comics] = await Promise.all([
        commonsPins(query, "Мемы", page, 5),
        xkcdPins(cursor + 1, 3),
      ]);
      return [...meme, ...comics];
    }

    // Обои: Wallhaven отдаёт готовые превью с точными размерами.
    if (category === "Обои") {
      const queries = queriesFor("Обои");
      return await wallhavenPins(queries[cursor % queries.length], "Обои", page, 8);
    }

    // Космос: NASA images (public domain) плюс Commons для разнообразия.
    if (category === "Космос") {
      const queries = queriesFor("Космос");
      const phrase = queries[cursor % queries.length];
      const [nasa, common] = await Promise.all([
        nasaPins(phrase, "Космос", page, 8),
        commonsPins(phrase, "Космос", page, 4),
      ]);
      return [...nasa, ...common];
    }

    // Природа: iNaturalist (только CC0/CC BY/CC BY-SA у каждого фото) плюс Commons.
    if (category === "Природа") {
      const queries = queriesFor("Природа");
      const [nature, common] = await Promise.all([
        inaturalistPins(NATURE_TAXA[cursor % NATURE_TAXA.length], "Природа", page, 6),
        commonsPins(queries[cursor % queries.length], "Природа", page, 4),
      ]);
      return [...nature, ...common];
    }

    const terms = category ? MUSEUM_TERMS[category] : undefined;
    // проверка category рядом с terms — иначе TS не видит, что строка уже не undefined
    if (terms && category) {
      const [met, cleveland, wellcome] = await Promise.all([
        metPins(terms.met, category, page, 5),
        clevelandPins(terms.cleveland, category, page, 5),
        terms.wellcome
          ? wellcomePins(terms.wellcome, category, page, 4)
          : Promise.resolve([] as Pin[]),
      ]);
      return [...met, ...cleveland, ...wellcome];
    }

    // общий фид и остальные категории — Wikimedia Commons + WordPress Photo
    // Directory (CC0): общие темы, которых мало в музейных коллекциях.
    const queries = queriesFor(category);
    const phrase = queries[cursor % queries.length];
    const wpQuery = category ? (WORDPRESS_TERMS[category] ?? phrase) : phrase;
    const common = Promise.all([
      commonsPins(phrase, category ?? "идеи", page, 6),
      wordpressPhotoPins(wpQuery, category ?? "идеи", page, 4),
    ]).then(([commons, wp]) => [...wp, ...commons]);

    // Общая лента: к Commons периодически подмешиваем мемы и обои, иначе они
    // видны только тем, кто зашёл в категорию. Периоды разные (3 и 4), чтобы
    // страницы не совпадали и лента не выглядела однообразной.
    if (!category) {
      const groups: Array<Promise<Pin[]>> = [common];
      if (cursor % 3 === 0) groups.push(xkcdPins(Math.floor(cursor / 3) + 1, 3));
      if (cursor % 4 === 0) groups.push(wallhavenPins("abstract", "Обои", Math.floor(cursor / 4) + 1, 4));
      return (await Promise.all(groups)).flat();
    }

    return await common;
  } catch {
    return [];
  }
}

// ── Вектор вкуса (умная лента) ───────────────────────────────────────────
// Сумма векторов лайкнутых (вес 1) и сохранённых (вес 2) пинов из
// .cache/vectors.json — эмбеддингов вызывать не нужно, только сложение.
// Результат кэшируется на 10 минут: лента листается часто, лайки редки.

type SearchProfile = {
  vector: number[] | null;
  count: number;
  lastUsedAt: number | null;
  model: string | null;
  dim: number;
  version: string;
};
type TasteIds = {
  userId: string | null;
  likeIds: string[];
  saveIds: string[];
  hideIds?: string[];
  search?: SearchProfile;
};
// Профиль персонализации: вкус по лайкам/сохранениям (раздельно по видам
// векторов) + история поиска (сырой вектор запросов).
type Taste = {
  text: number[] | null;
  image: number[] | null;
  search: number[] | null;
  exclude: Set<string>;
  // «Меньше такого»: эти пины не показываем в ленте этому пользователю.
  hidden: Set<string>;
  version: string;
  reason: string;
};

const PERSONAL_SLOTS = 16; // ~80% страницы

function sumVectors(
  ids: string[],
  vectors: Map<string, number[]>,
  weights: number[],
  dim: number,
): number[] | null {
  const acc = new Array<number>(dim).fill(0);
  let total = 0;
  ids.forEach((id, i) => {
    const vector = vectors.get(id);
    if (!vector) return;
    const weight = weights[i] ?? 1;
    const len = Math.min(dim, vector.length);
    for (let j = 0; j < len; j++) acc[j] += weight * vector[j];
    total += weight;
  });
  return total > 0 ? acc : null;
}

async function tasteFrom(profile: TasteIds): Promise<Taste | null> {
  const store = await loadStore();
  if (!profile.userId || store.items.length === 0) return null;

  const textVectors = new Map<string, number[]>();
  const imageVectors = new Map<string, number[]>();
  for (const it of store.items) {
    if (it.kind === "text") textVectors.set(it.pin.id, it.vector);
    else imageVectors.set(it.pin.id, it.vector);
  }
  const likeIds = profile.likeIds;
  const saveIds = profile.saveIds;
  const hideIds = profile.hideIds ?? [];
  const hidden = new Set(hideIds);
  const all = [...likeIds, ...saveIds];
  const weights = [...likeIds.map(() => 1), ...saveIds.map(() => 2)];
  const text = sumVectors(all, textVectors, weights, store.dim);
  const image = sumVectors(all, imageVectors, weights, store.dim);
  const rawSearch = profile.search?.vector;
  const search =
    rawSearch && rawSearch.length === store.dim && profile.search?.count ? rawSearch : null;

  if (!text && !image && !search && hidden.size === 0) return null;
  const version = `${profile.search?.version ?? "0"}:${likeIds.length}:${saveIds.length}:${hidden.size}`;
  const reason =
    search && (text || image)
      ? "подборка для вас"
      : search
        ? "похоже на ваши поиски"
        : "похоже на ваши сохранения";
  return {
    text,
    image,
    search,
    exclude: new Set([...all, ...hideIds]),
    hidden,
    version,
    reason,
  };
}

// Сумма векторов вкуса пересчитывается по всему vectors.json на каждый заход с
// сессией: дорого и повторяется, пока лайки/сохранения/скрытые не изменились.
// Кэш по отпечатку профиля (тот же набор id и версия поиска) снимает эту работу
// с горячего пути, но по-прежнему сразу видит новое действие пользователя.
const TASTE_CACHE_MAX = 200;
const TASTE_TTL_MS = 10 * 60 * 1000;
const tasteCache = new Map<string, { at: number; taste: Taste | null }>();

async function getTaste(session: string | null | undefined): Promise<Taste | null> {
  if (!session) return null;
  // Запрос в бэкенд лёгкий (SQLite), но тоже входит в общий бюджет: упавший
  // или занятый бэкенд не должен задерживать ленту.
  const ids = await withDeadline<TasteIds | null>(
    backendJson<TasteIds>("/api/taste/profile", { session, timeoutMs: 1200 }),
    null,
    1200,
  );
  if (!ids) return null; // бэкенд недоступен — обычная лента
  const userId = ids.userId ?? "";
  // Число векторов в хранилище входит в отпечаток: пока лайкнутый внешний пин
  // доиндексируется в фоне, вкус по нему ещё пуст; как только вектор появился,
  // ключ меняется и вкус пересчитывается сразу, не дожидаясь TTL кэша.
  const store = await loadStore();
  const fingerprint = createHash("sha1")
    .update(JSON.stringify(ids))
    .update(`:${store.items.length}`)
    .digest("hex")
    .slice(0, 16);
  const key = `${userId}:${fingerprint}`;
  const hit = tasteCache.get(key);
  if (hit && hit.at + TASTE_TTL_MS > Date.now()) return hit.taste;
  const taste = await tasteFrom(ids);
  if (tasteCache.size >= TASTE_CACHE_MAX) {
    const oldest = tasteCache.keys().next().value;
    if (oldest !== undefined) tasteCache.delete(oldest);
  }
  tasteCache.set(key, { at: Date.now(), taste });
  return taste;
}

// ── Фоновая доиндексация пинов из ленты ──────────────────────────────────
// Векторный индекс покрывает загруженные пины и то, что успел обойти
// индексатор. Внешние пины (Openverse, Wallhaven, WP Photo Directory, музеи…)
// приходят в ленту динамически, и без вектора лайк такого пина не даёт вкуса,
// а «похожие» на него пусты. Поэтому при сборке страницы просим бэкенд в фоне
// доиндексировать новые карточки (POST /api/embeddings/index-pins). Запрос не
// задерживает ответ ленты; при сбое метка попытки снимается, и следующая
// страница попробует снова.
const WARM_TTL_MS = 30 * 60 * 1000;
const WARM_MAX_IN_FLIGHT = 2;
const WARM_BATCH = 20;
const warmTried = new Map<string, number>();
let warmInFlight = 0;

async function warmVectorIndex(pins: Pin[]): Promise<void> {
  try {
    const candidates = pins.filter((pin) => pin.sourceUrl);
    if (candidates.length === 0 || warmInFlight >= WARM_MAX_IN_FLIGHT) return;
    const store = await loadStore();
    const kinds = new Map<string, Set<string>>();
    for (const item of store.items) {
      let set = kinds.get(item.pin.id);
      if (!set) kinds.set(item.pin.id, (set = new Set()));
      set.add(item.kind);
    }
    const now = Date.now();
    const todo = candidates.filter((pin) => {
      const have = kinds.get(pin.id);
      if (have?.has("text") && have?.has("image")) return false;
      const tried = warmTried.get(pin.id);
      return !tried || now - tried >= WARM_TTL_MS;
    });
    if (todo.length === 0) return;
    const batch = todo.slice(0, WARM_BATCH);
    for (const pin of batch) warmTried.set(pin.id, now);
    if (warmTried.size > 4000) {
      for (const [id, at] of warmTried) if (now - at >= WARM_TTL_MS) warmTried.delete(id);
    }
    const headers: Record<string, string> = { "content-type": "application/json" };
    const token = process.env.PINLY_EMBED_TOKEN;
    if (token) headers["x-pinly-embed"] = token;
    warmInFlight++;
    try {
      const res = await fetch(`${BACKEND_URL}/api/embeddings/index-pins`, {
        method: "POST",
        headers,
        body: JSON.stringify({ pins: batch }),
        signal: AbortSignal.timeout(60_000),
      });
      if (!res.ok) throw new Error(`index-pins ${res.status}`);
    } catch (err) {
      for (const pin of batch) warmTried.delete(pin.id);
      throw err;
    } finally {
      warmInFlight--;
    }
  } catch {
    // Фон: недоступный бэкенд не должен ломать выдачу ленты
  }
}

// Персональные кандидаты: близко к вкусу и/или истории поиска, без того,
// что уже лайкнуто/сохранено, в нужной категории; курсор листает подборку.
async function personalizedPins(
  taste: Taste,
  category: string | undefined,
  cursor: number,
): Promise<Pin[]> {
  const k = PERSONAL_SLOTS * (cursor + 1) + 60;
  const scored = new Map<string, number>();
  const addHits = (hits: Array<{ pin: Pin; score: number }>, weight: number) => {
    for (const hit of hits) {
      const value = hit.score * weight;
      const current = scored.get(hit.pin.id);
      if (current === undefined || value > current) scored.set(hit.pin.id, value);
    }
  };

  // Независимые проходы по векторам — параллельно: задержки не складываются.
  const hits = await Promise.all([
    taste.text
      ? searchVectors(taste.text, k, undefined, "text", {
          kinds: ["text"],
          minScore: MIN_SCORE_TEXT,
          centeredQuery: true,
        }).then((rows) => ({ rows, weight: 0.6 }))
      : null,
    taste.image
      ? searchVectors(taste.image, k, undefined, "image", {
          kinds: ["image"],
          minScore: MIN_SCORE_IMAGE_IMAGE,
          centeredQuery: true,
        }).then((rows) => ({ rows, weight: 0.6 }))
      : null,
    taste.search
      ? searchVectors(taste.search, k, undefined, "text", {
          kinds: ["text"],
          minScore: MIN_SCORE_TEXT,
        }).then((rows) => ({ rows, weight: 0.4 }))
      : null,
    taste.search
      ? searchVectors(taste.search, k, undefined, "image", {
          kinds: ["image"],
          minScore: MIN_SCORE_IMAGE,
        }).then((rows) => ({ rows, weight: 0.4 }))
      : null,
  ]);
  for (const group of hits) {
    if (group) addHits(group.rows, group.weight);
  }

  const store = await loadStore();
  const byId = new Map(store.items.map((it) => [it.pin.id, it.pin]));
  return [...scored.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([id]) => byId.get(id))
    .filter((p): p is Pin => Boolean(p))
    .filter((p) => !taste.exclude.has(p.id) && (!category || p.category === category))
    .slice(cursor * PERSONAL_SLOTS, cursor * PERSONAL_SLOTS + PERSONAL_SLOTS);
}

// Счётчик сохранений для не-своих пинов (свои отдают saves сами).
// Бэкенд режет список до 50 id, поэтому страница ленты (20 карточек) всегда
// укладывается в один запрос, а URL не разрастается.
async function fetchSaves(ids: string[]): Promise<Record<string, number>> {
  if (ids.length === 0) return {};
  const wanted = ids.slice(0, 50);
  const data = await backendJson<{ counts: Record<string, number> }>(
    `/api/saves-count?ids=${wanted.map(encodeURIComponent).join(",")}`,
  );
  return data?.counts ?? {};
}

function mockPage(category: string | undefined, cursor: number): FeedPage {
  const source = category ? PINS.filter((p) => p.category === category) : PINS;
  const pins = source.slice(cursor * PAGE_SIZE, (cursor + 1) * PAGE_SIZE);
  const next = cursor + 1;
  return { pins, nextCursor: next * PAGE_SIZE < source.length ? next : null };
}

// Локальный поиск по мокам — последний довод, когда внешние источники
// не ответили или не нашли ничего.
function localMockSearch(query: string, cursor: number): FeedPage {
  const lower = query.toLowerCase();
  const matches = PINS.filter(
    (p) =>
      p.title.toLowerCase().includes(lower) ||
      p.tags.some((t) => t.toLowerCase().includes(lower)) ||
      p.category.toLowerCase().includes(lower),
  );
  return {
    pins: matches.slice(cursor * PAGE_SIZE, (cursor + 1) * PAGE_SIZE),
    nextCursor: (cursor + 1) * PAGE_SIZE < matches.length ? cursor + 1 : null,
  };
}

// Пороги косинуса для ЦЕНТРИРОВАННЫХ векторов ruCLIP (см. vector-store.ts,
// STORE_VERSION 4). Замерено на индексе проекта: несвязанные тексты дают
// 0.0–0.1, осмысленное совпадение — 0.35–0.5; пара «текст ↔ картинка» имеет
// свою, гораздо более низкую шкалу (верное совпадение ~0.07, случайное ~0.02),
// поэтому порог зависит от вида вектора, а не один на всё.
const MIN_SCORE_TEXT = Number(process.env.SEARCH_TEXT_MIN_SCORE ?? 0.25);
const MIN_SCORE_IMAGE = Number(process.env.SEARCH_IMAGE_HIT_MIN_SCORE ?? 0.05);
const MIN_SCORE_IMAGE_IMAGE = Number(process.env.SEARCH_IMAGE_IMAGE_MIN_SCORE ?? 0.15);

/** Латинская раскладка → кириллица: иначе «tort» не находит «торт». */
const TRANSLIT: Record<string, string> = {
  sh: "ш", ch: "ч", zh: "ж", kh: "х", yu: "ю", ya: "я", yo: "ё",
  a: "а", b: "б", v: "в", g: "г", d: "д", e: "е", z: "з", i: "и",
  k: "к", l: "л", m: "м", n: "н", o: "о", p: "п", r: "р", s: "с",
  t: "т", u: "у", f: "ф", h: "х", c: "ц", y: "ы", j: "й", w: "в",
};

/** «tort» → «торт», «spalnya» → «спальня». Пусто, если кириллицы уже хватает. */
function toCyrillic(query: string): string | null {
  const lower = query.toLowerCase().trim();
  if (!lower || !/[a-z]/.test(lower)) return null;
  let out = "";
  for (let i = 0; i < lower.length; ) {
    const two = lower.slice(i, i + 2);
    if (TRANSLIT[two]) {
      out += TRANSLIT[two];
      i += 2;
      continue;
    }
    const one = lower[i];
    out += TRANSLIT[one] ?? one;
    i += 1;
  }
  return out;
}

/** Точное совпадение по заголовку/тегам — прибавка к смысловой оценке. */
function lexicalBoost(pin: Pin, query: string): number {
  const needle = query.toLowerCase().trim();
  if (!needle) return 0;
  const words = needle.split(/\s+/).filter((w) => w.length >= 3);
  const haystack = `${pin.title} ${pin.tags.join(" ")} ${pin.category}`.toLowerCase();
  if (haystack.includes(needle)) return 0.2;
  return words.some((w) => haystack.includes(w)) ? 0.08 : 0;
}

// Поиск: смысловой (векторный) + точный (заголовок/теги), затем внешние
// источники, затем моки. Раньше векторная ветка отвечала первой же непустой
// выдачей без порога — то есть на любой запрос возвращала 20 «ближайших»
// пинов, даже когда среди них ничего по смыслу не было, и внешние источники
// были недостижимы.
async function semanticSearch(query: string, limit: number): Promise<Array<{ pin: Pin; score: number }>> {
  if (!embeddingsEnabled()) return [];
  // ruCLIP понимает только русский, поэтому латинский запрос пробуем и в
  // переводе на русский (локальный OPUS-MT-tiny), и в самодельном транслите —
  // он бесплатный и покрывает случаи, когда переводчик молчит.
  const variants = [query, toCyrillic(query)];
  const translated = await translateToRussian(query).catch(() => null);
  if (translated && !variants.includes(translated)) variants.push(translated);
  const usable = variants.filter((q): q is string => Boolean(q));
  const [store, embeddings] = await Promise.all([loadStore(), embedTexts(usable)]);
  if (store.items.length === 0 || !embeddings?.length) return [];

  const seen = new Map<string, { pin: Pin; score: number }>();
  for (let i = 0; i < usable.length; i++) {
    const emb = embeddings[i];
    if (!emb) continue;
    // text-кандидаты сравниваем в пространстве mean.text, image-кандидаты —
    // в mean.image: у каждой пары своя шкала и свой порог.
    const textHits = await searchVectors(emb, limit, undefined, "text", {
      kinds: ["text"],
      minScore: MIN_SCORE_TEXT,
    });
    const imageHits = await searchVectors(emb, limit, undefined, "image", {
      kinds: ["image"],
      minScore: MIN_SCORE_IMAGE,
    });
    for (const hit of [...textHits, ...imageHits]) {
      const score = hit.score + lexicalBoost(hit.pin, query);
      const current = seen.get(hit.pin.id);
      if (!current || score > current.score) seen.set(hit.pin.id, { pin: hit.pin, score });
    }
  }
  return [...seen.values()].sort((a, b) => b.score - a.score).slice(0, limit);
}

// Порог круглого перевода: косинус оригинала и возврата по ruCLIP. Замер на
// осмысленных запросах даёт 0.9+; разъехавшийся перевод (модель не знает слов)
// падает ниже 0.7. Ниже порога запрос наружу не переводим — сомнительный
// перевод внешнему API хуже, чем его отсутствие.
const ROUNDTRIP_MIN_COSINE = Number(process.env.TRANSLATE_MIN_COSINE ?? 0.75);

/** Перевод запроса на английский для внешних API или null, если ненадёжен. */
async function translateForExternal(query: string): Promise<string | null> {
  if (!/[а-яё]/i.test(query)) return null; // уже латиница — перевод не нужен
  const payload = await fetch(`${BACKEND_URL}/api/translate`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: query, roundtrip: true }),
    signal: AbortSignal.timeout(15_000),
  });
  if (!payload.ok) return null;
  const data = (await payload.json()) as { translated?: string; roundtripCosine?: number };
  if (!data.translated) return null;
  if ((data.roundtripCosine ?? 0) < ROUNDTRIP_MIN_COSINE) return null;
  return data.translated;
}

/** Латинский запрос → русский для ruCLIP: обратное направление той же пары. */
async function translateToRussian(query: string): Promise<string | null> {
  if (!/[a-z]/i.test(query) || /[а-яё]/i.test(query)) return null;
  const payload = await fetch(`${BACKEND_URL}/api/translate`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: query, target: "ru" }),
    signal: AbortSignal.timeout(15_000),
  });
  if (!payload.ok) return null;
  const data = (await payload.json()) as { translated?: string };
  return data.translated ?? null;
}

async function searchedPins(
  query: string,
  category: string | undefined,
  cursor: number,
): Promise<FeedPage> {
  // На первой странице: сначала смысл, потом всё остальное теми же группами.
  const semantic = cursor === 0 ? await semanticSearch(query, PAGE_SIZE).catch(() => []) : [];
  if (semantic.length > 0) {
    return { pins: semantic.map((hit) => hit.pin), nextCursor: null };
  }

  // Русский запрос наружу идёт в переводе (внешние API англоязычные), если
  // перевод надёжен по круглому гейту; иначе — как есть.
  const externalQuery = await translateForExternal(query).catch(() => null);
  const q = externalQuery ?? query;

  // свои пины, Wikimedia Commons и Openverse не зависят друг от друга —
  // ждём их вместе: последовательные await складывали бы задержки в сумму
  const [userHits, commonsHits, organic] = await Promise.all([
    withDeadline(fetchUserPins({ q: query, limit: 4 }), [] as Pin[]),
    withDeadline(commonsPins(q, category ?? "идеи", cursor + 1, 4), [] as Pin[]),
    withDeadline(searchOpenverse(q, cursor + 1, PAGE_SIZE).catch(() => null), null),
  ]);

  // Пусто или API недоступен (странный запрос, конец выдачи, лимит) — моки,
  // лучше чем пустая страница.
  const rest = organic?.pins.length
    ? { pins: organic.pins, nextCursor: cursor + 1 < organic.pageCount ? cursor + 1 : null }
    : localMockSearch(query, cursor);

  return {
    pins: mergeGroups([
      { pins: userHits, reason: "на Pinly" },
      { pins: commonsHits, reason: "из Wikimedia Commons" },
      { pins: rest.pins, reason: "из открытых источников" },
    ]),
    nextCursor: rest.nextCursor,
  };
}

/** Страница ленты. Курсор = номер страницы.
 *
 *  Ответ живёт в памяти 15 секунд: SSR главной, prefetch Next и догрузка
 *  курсором часто просят одну и ту же страницу в одну и ту же секунду, а за
 *  каждым ответом — веер из трёх-четырёх внешних API.
 */
export async function getFeedPage(opts: {
  category?: string;
  q?: string;
  cursor?: number;
  session?: string | null;
}): Promise<FeedPage> {
  // Профиль резолвим до ключа кэша: версия истории поиска входит в ключ,
  // иначе после нового поиска лента отдавала бы старую персональную страницу.
  const q = opts.q?.trim();
  const profile = !q && opts.session ? await getTaste(opts.session) : null;
  const key = feedKey({ ...opts, profileVersion: profile?.version ?? "0" });

  const fresh = pageCache.get(key);
  if (fresh && fresh.at + ttlFor(opts.session) > Date.now()) return fresh.page;

  // Тот же запрос уже собирается — дождаться дешевле, чем повторить веер
  // заново.
  const flight = pending.get(key);
  if (flight) return flight;

  // Анонимная страница общая для всех и переживает рестарт процесса: читаем
  // дисковый кеш (.cache/feed), как у провайдеров. Персональные страницы на
  // диск не пишем — ключ по сессии и собственных записей было бы слишком много.
  if (!opts.session) {
    const disk = await readDiskPage(key, ttlFor(null));
    if (disk) {
      const page = trimFeedPage(disk);
      remember(key, page);
      return page;
    }
  }

  const task = buildFeedPage({ ...opts, profile }).then((full) => {
    // Прогрев векторов нужен по полным пинам (tags/title), наружу отдаём
    // урезанную карточную версию.
    void warmVectorIndex(full.pins);
    const page = trimFeedPage(full);
    remember(key, page);
    if (!opts.session) void writeDiskPage(key, page);
    return page;
  });
  pending.set(key, task);
  try {
    return await task;
  } finally {
    // Ошибка не кэшируется: следующий запрос попробует снова, а не получает
    // чужой провал весь TTL.
    pending.delete(key);
  }
}

// Ключ страницы: кто просит, категория, запрос и номер страницы. Хеш сессии
// вместо cookie — персональная подборка не должна уезжать к другому
// посетителю, а полный ключ в памяти хранить лишним секретом нельзя.
function feedKey(opts: {
  category?: string;
  q?: string;
  cursor?: number;
  session?: string | null;
  profileVersion?: string;
}): string {
  const who = opts.session
    ? createHash("sha256").update(opts.session).digest("hex").slice(0, 16)
    : "anon";
  return `${who}|${opts.category ?? ""}|${opts.q?.trim().toLowerCase() ?? ""}|${opts.cursor ?? 0}|${opts.profileVersion ?? "0"}`;
}

// Анонимная страница живёт дольше: она одна на всех, и её кеш снимает веер
// внешних API. Персональная — короче, чтобы лайк/поиск/скрытие применились
// быстро (ключ уже включает версию профиля, так что старая не отдастся).
const PAGE_TTL_ANON_MS = 60_000;
const PAGE_TTL_PERSONAL_MS = 15_000;
const PAGE_CACHE_MAX = 400;
const pageCache = new Map<string, { at: number; page: FeedPage }>();
const pending = new Map<string, Promise<FeedPage>>();

function ttlFor(session: string | null | undefined): number {
  return session ? PAGE_TTL_PERSONAL_MS : PAGE_TTL_ANON_MS;
}

const FEED_CACHE_DIR = join(process.cwd(), ".cache", "feed");

async function readDiskPage(key: string, ttl: number): Promise<FeedPage | null> {
  try {
    const file = join(FEED_CACHE_DIR, `${createHash("sha1").update(key).digest("hex")}.json`);
    const raw = await readFile(file, "utf8");
    const entry = JSON.parse(raw) as { at: number; page: FeedPage };
    if (Date.now() - entry.at < ttl) return entry.page;
  } catch {
    // нет файла или он битый — собираем страницу заново
  }
  return null;
}

async function writeDiskPage(key: string, page: FeedPage): Promise<void> {
  try {
    await mkdir(FEED_CACHE_DIR, { recursive: true });
    const file = join(FEED_CACHE_DIR, `${createHash("sha1").update(key).digest("hex")}.json`);
    await writeFile(file, JSON.stringify({ at: Date.now(), page }));
  } catch {
    // диск недоступен — работаем на памяти
  }
}

// Живёт в памяти процесса: при нескольких воркерах кэш не синхронизируется, и
// это нормально — он снимает дубли, а не гарантирует идентичную выдачу.
function remember(key: string, page: FeedPage): void {
  while (pageCache.size >= PAGE_CACHE_MAX) {
    const oldest = pageCache.keys().next().value;
    if (oldest === undefined) break;
    pageCache.delete(oldest);
  }
  pageCache.set(key, { at: Date.now(), page });
}

async function buildFeedPage(opts: {
  category?: string;
  q?: string;
  cursor?: number;
  session?: string | null;
  profile?: Taste | null;
}): Promise<FeedPage> {
  const { category, q, cursor = 0, profile } = opts;

  const query = q?.trim();
  if (query) return searchedPins(query, category, cursor);

  // Лента: свои загрузки → персональная подборка (вкус + история поиска) →
  // дополнительные источники (музеи/коммонс/рецепты) → ротация категорий.
  // Независимые запросы идут параллельно.
  const queries = queriesFor(category);
  const openversePage = Math.floor(cursor / queries.length) + 1;

  // Персональная подборка идёт параллельно внешним источникам, а не после них:
  // время страницы = максимум веток, а не сумма. Каждая ветка ограничена общим
  // бюджетом и при опоздании отдаёт пустой результат (лента всё равно соберётся
  // из того, что успело прийти, — моки и дисковый кеш провайдеров уже есть).
  const organicTask = withDeadline(
    searchOpenverse(
      queries[cursor % queries.length],
      openversePage,
      PAGE_SIZE,
      category ?? "Открытый контент",
    ).catch(() => null),
    null,
  );
  const restTask = Promise.all([
    cursor === 0
      ? withDeadline(fetchUserPins({ category, limit: 6 }), [] as Pin[])
      : Promise.resolve([] as Pin[]),
    withDeadline(categoryExtras(category, cursor, openversePage), [] as Pin[]),
    profile
      ? withDeadline(personalizedPins(profile, category, cursor), [] as Pin[])
      : Promise.resolve([] as Pin[]),
  ]);

  const organic = await organicTask;
  // Openverse не ответил (429/таймаут) или его выдача пуста, а категория не
  // задана: общие английские фразы в Commons и WP Photo Directory дают 0–2
  // карточки на страницу. Подстраховываемся подборкой из категорий — у каждой
  // свои живые источники (Wallhaven, iNaturalist, NASA, MealDB, музеи).
  const fallbackTask =
    (!organic || organic.pins.length === 0) && !category
      ? withDeadline(fallbackCategoryExtras(cursor), [] as Pin[])
      : Promise.resolve([] as Pin[]);

  const [uploads, extras, personal] = await restTask;
  const fallback = await fallbackTask;
  const personalReason = profile?.reason ?? "похоже на ваши сохранения";
  // Лайкнутые, сохранённые и скрытые («меньше такого») пины в ленту не
  // возвращаем ни в одной группе: taste.exclude — их объединение. Раньше здесь
  // фильтровались только скрытые, и лайкнутый пин снова попадался в выдаче.
  const excluded = profile?.exclude;
  const withoutHidden = (pins: Pin[]) =>
    excluded?.size ? pins.filter((pin) => !excluded.has(pin.id)) : pins;

  if (organic && organic.pins.length > 0) {
    const last = openversePage >= organic.pageCount && personal.length === 0;
    return {
      pins: withoutHidden(
        mergeGroups([
          { pins: uploads, reason: "новое на Pinly" },
          { pins: personal, reason: personalReason },
          { pins: extras, reason: category ? `к категории «${category}»` : "подборка музеев" },
          { pins: organic.pins, reason: category ? `к категории «${category}»` : "из открытых источников" },
        ]),
      ),
      nextCursor: last ? null : cursor + 1,
    };
  }
  const mock = mockPage(category, cursor);
  const pins = withoutHidden(
    mergeGroups([
      { pins: uploads, reason: "новое на Pinly" },
      { pins: personal, reason: personalReason },
      { pins: extras, reason: category ? `к категории «${category}»` : "подборка музеев" },
      { pins: fallback, reason: "из разных разделов" },
      { pins: mock.pins, reason: "подборка Pinly" },
    ]),
  );
  // Сбой Openverse (429/таймаут/обрыв) — не конец ленты: моки кончаются на
  // 10-й странице, и раньше вместе с ними обрывалось листание. Следующий
  // курсор уводит на другой запрос ротации и даёт источнику шанс ответить
  // из кэша или после паузы. Пустую страницу клиент обрабатывает сам.
  if (!organic) {
    return { pins, nextCursor: cursor + 1 };
  }
  // Openverse ответил, но пусто: продолжаем, пока живы моки или есть
  // персональные пины; дальше — честный конец выдачи.
  const exhausted = openversePage >= organic.pageCount && personal.length === 0 && mock.nextCursor === null;
  return {
    pins,
    nextCursor: exhausted ? null : cursor + 1,
  };
}

// Один пин: свой (id "up-…"), деталь внешнего источника или мок. Обёрнут в
// React.cache(): generateMetadata и контент страницы просят один и тот же пин
// в одном запросе, без обёртки он тянулся бы дважды (и кэш сохранений тоже).
async function loadPinById(id: string, session?: string | null): Promise<Pin | undefined> {
  const { source, rest } = splitId(id);

  if (source === UPLOAD_SOURCE) {
    // бэкенд недоступен — undefined, и страница честно отдаст 404.
    // Сессия пробрасывается, чтобы владелец видел свой необработанный пин
    // (трекер), а гость по-прежнему получал 404 до публикации.
    return (await backendJson<Pin>(`/api/pin/${id}`, { timeoutMs: 3000, session })) ?? undefined;
  }

  const loader = DETAIL_LOADERS[source];
  // id пинов известен заранее — деталь и счётчик сохранений можно не ждать по очереди
  const detail = loader ? loader(rest) : Promise.resolve(PINS.find((p) => p.id === id));
  const [pin, counts] = await Promise.all([detail, fetchSaves([id])]);
  return pin ? { ...pin, saves: counts[pin.id] ?? 0 } : undefined;
}

export const getPinById = cache(loadPinById);

// Похожие: единый путь — бэкенд (порог по паре видов, живые карточки из БД,
// фолбэк по категории/тегам); затем related источника, для моков — теги.
export async function getRelated(pin: Pin, limit = 12): Promise<Pin[]> {
  const similar = await backendJson<{ pins: Pin[] }>(
    `/api/pin/${encodeURIComponent(pin.id)}/similar?limit=${limit}`,
    { timeoutMs: 3000 },
  );
  if (similar?.pins?.length) return similar.pins.slice(0, limit);

  const { source, rest } = splitId(pin.id);
  if (source === UPLOAD_SOURCE) {
    // свои пины: сначала другие загрузки той же категории, потом моки
    const sameCategory = (
      await fetchUserPins({ category: pin.category, limit: limit + 1 })
    ).filter((p) => p.id !== pin.id);
    if (sameCategory.length > 0) return sameCategory.slice(0, limit);
  } else if (source === "ov") {
    const query = pin.tags[0] || pin.title.split(" ").slice(0, 3).join(" ") || pin.category;
    return getOpenverseRelated(rest, query, limit).catch(() => []);
  }

  const sameCategory = PINS.filter((p) => p.id !== pin.id && p.category === pin.category);
  const sharedTags = PINS.filter(
    (p) =>
      p.id !== pin.id && p.category !== pin.category && p.tags.some((t) => pin.tags.includes(t)),
  );
  return [...sameCategory, ...sharedTags].slice(0, limit);
}
