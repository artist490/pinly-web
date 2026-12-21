// Провайдер Openverse (api.openverse.org): поиск CC-изображений по запросу.
// Запросы кэшируются, картинки отдаются через weserv-прокси.

import { cached } from "@/lib/server/providers/cache";
import { isBrokenImageUrl } from "@/lib/server/providers/broken-hosts";
import type { Pin } from "@/lib/pin";

// Slash в конце обязателен: без него API отвечает 301, и каждый запрос
// стоит лишнего round-trip.
const API = "https://api.openverse.org/v1/images/";
// 3 с: обычный ответ Openverse — доли секунды, а держать ленту на
// недоступном источнике незачем. Неудача уходит в адаптивный backoff кэша, и
// следующие запросы сразу получают fallback на моки.
const TIMEOUT_MS = 3000;

// Когда Openverse ответил 429, он присылает Retry-After (у анонимного лимита
// это может быть почти сутки). Пока пауза не вышла, не шлём новые запросы:
// иначе каждый курсор ленты ждёт таймаут и тратит лимит впустую.
let blockedUntil = 0;

async function fetchJson(url: string): Promise<unknown> {
  if (blockedUntil > Date.now()) {
    throw new Error("Openverse: лимит исчерпан, ждём Retry-After");
  }
  // Одна попытка без повтора: на горячем пути (SSR ленты) повтор при сетевой
  // ошибке удваивал бы ожидание именно тогда, когда источник и так недоступен.
  // OPENVERSE_API_KEY поднимает лимиты с 200/день до 10000/день
  // (бесплатная регистрация на api.openverse.org).
  const headers: Record<string, string> = { Accept: "application/json" };
  const key = process.env.OPENVERSE_API_KEY;
  if (key) headers.Authorization = `Bearer ${key}`;
  const res = await fetch(url, {
    signal: AbortSignal.timeout(TIMEOUT_MS),
    headers,
  });
  if (res.status === 429) {
    const retryAfter = Number(res.headers.get("retry-after"));
    const waitMs = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter * 1000 : 60_000;
    const maxMs = 24 * 60 * 60 * 1000;
    blockedUntil = Date.now() + Math.min(Math.max(waitMs, 30_000), maxMs);
    throw new Error(`Openverse 429 (retry after ${retryAfter}s)`);
  }
  if (!res.ok) throw new Error(`Openverse ${res.status} @ ${url}`);
  return res.json();
}
type OvTag = { name: string };
type OvImage = {
  id: string;
  title: string;
  url: string;
  foreign_landing_url: string;
  creator: string | null;
  creator_url: string | null;
  license: string;
  license_version: string;
  provider: string;
  tags: OvTag[];
  width: number | null;
  height: number | null;
};

function normalize(img: OvImage, category: string): Pin | null {
  if (isBrokenImageUrl(img.url)) return null;
  const width = img.width || 800;
  const height = img.height || 1200;
  return {
    id: `ov-${img.id}`,
    title: img.title?.trim() || "Без названия",
    description: "",
    category,
    tags: (img.tags ?? [])
      .map((t) => t.name)
      .filter((t) => t && t.length <= 24)
      .slice(0, 6),
    author: img.creator || img.provider || "Неизвестный автор",
    width,
    height,
    seed: img.id,
    likes: 0,
    sourceUrl: img.url,
    pageUrl: img.foreign_landing_url,
    license: `${img.license} ${img.license_version}`.trim(),
    provider: img.provider,
  };
}

export type OpenversePage = {
  pins: Pin[];
  pageCount: number;
};

export async function searchOpenverse(
  query: string,
  page: number, // 1-based
  pageSize = 20,
  // Категория для показа: запрос ленты английский («cozy interior design»),
  // а показывать пользователю надо русское имя категории. Без этого чип
  // категории на странице пина вёл в ленту, которой не существует.
  label?: string,
): Promise<OpenversePage> {
  const params = new URLSearchParams({
    q: query,
    page: String(page),
    page_size: String(pageSize),
    // вертикальные и квадратные картинки — масонри выглядит живее
    aspect_ratio: "tall,square,wide",
    mature: "false",
    // только лицензии, разрешающие коммерческое использование и производные:
    // по умолчанию Openverse отдаёт и by-nc / by-nd (см. docs/content-licensing.md)
    license: "by,by-sa,cc0,pdm",
  });
  const data = await cached(
    `ov-lic:${query}:${page}:${pageSize}`,
    () =>
      fetchJson(`${API}?${params}`) as Promise<{
        result_count: number;
        page_count: number;
        results: OvImage[];
      }>,
  );
  const pageCount = Math.min(data.page_count ?? 1, 20); // глубокие страницы не нужны
  return {
    pins: (data.results ?? [])
      .map((img) => normalize(img, label ?? query))
      .filter((p): p is Pin => p !== null),
    pageCount: Math.max(pageCount, 1),
  };
}

export async function getOpenversePin(uuid: string): Promise<Pin | undefined> {
  try {
    const img = await cached(`ov-id:${uuid}`, () => fetchJson(`${API}${uuid}`) as Promise<OvImage>);
    return normalize(img, "открытый контент") ?? undefined;
  } catch {
    return undefined;
  }
}

export async function getOpenverseRelated(
  uuid: string,
  fallbackQuery: string,
  limit = 12,
): Promise<Pin[]> {
  // Сначала официальный related-эндпоинт, при сбое — поиск по тегу/названию.
  try {
    const data = await cached(
      `ov-rel:${uuid}`,
      () =>
        fetchJson(`${API}${uuid}/related?page_size=${limit}`) as Promise<{ results: OvImage[] }>,
    );
    if (data.results?.length) {
      return data.results
        .map((img) => normalize(img, "похожее"))
        .filter((p): p is Pin => p !== null);
    }
  } catch {
    // fallthrough
  }
  const alt = await searchOpenverse(fallbackQuery, 1, limit);
  return alt.pins.filter((p) => p.id !== `ov-${uuid}`);
}
