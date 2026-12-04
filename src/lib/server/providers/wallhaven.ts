// Wallhaven: обои и фото высокого разрешения. Без ключа, отдаёт точные
// размеры и готовые превью, поэтому в карточку попадает настоящая пропорция.
//
// Хост картинок — w.wallhaven.cc и th.wallhaven.cc (см. img-proxy.ts). Превью
// берём крупное (lg, ~1080px по длинной стороне): полный файл бывает на 4K и
// весит мегабайты, а карточке ленты столько не нужно.

import { cached } from "@/lib/server/providers/cache";
import type { Pin } from "@/lib/pin";
import { UA } from "@/lib/server/providers/ua";

type WhWallpaper = {
  id: string;
  url?: string;
  path?: string;
  dimension_x?: number;
  dimension_y?: number;
  category?: string;
  colors?: string[];
  resolution?: string;
  thumbs?: { large?: string; original?: string; small?: string };
};

type WhResponse = { data?: WhWallpaper[]; meta?: { total?: number; last_page?: number } };
// Деталь по id отдаёт data объектом, а поиск — массивом. Один и тот же ключ
// с разной формой, поэтому тип отдельный.
type WhSingle = { data?: WhWallpaper };

// Разделы Wallhaven: general — фото и арт, anime — аниме, people — люди.
// Чистота purity=100 — только безопасные обои: сайт публичный.
const SECTIONS = ["100", "010", "001"];

function whPinFrom(w: WhWallpaper, category: string): Pin | null {
  // крупное превью вместо оригинала: оригинал бывает 4K и весит десятки МБ
  const image = w.thumbs?.large || w.path;
  if (!image) return null;
  const width = w.dimension_x || 1920;
  const height = w.dimension_y || 1080;
  return {
    id: `wh-${w.id}`,
    title: `Обои ${w.resolution ?? `${width}×${height}`}`,
    description: "Обои высокого разрешения с Wallhaven.",
    category,
    tags: [w.category, w.resolution].filter((t): t is string => Boolean(t)).slice(0, 3),
    author: "Wallhaven",
    width,
    height,
    seed: w.id,
    likes: 0,
    sourceUrl: image,
    pageUrl: w.url ?? `https://wallhaven.cc/w/${w.id}`,
    license: "Wallhaven",
    provider: "wallhaven",
  };
}

export async function wallhavenPins(
  query: string,
  category: string,
  page: number,
  count = 8,
): Promise<Pin[]> {
  try {
    const section = SECTIONS[(page - 1) % SECTIONS.length];
    const params = new URLSearchParams({
      purity: "100",
      categories: section,
      sorting: query ? "relevance" : "toplist",
      page: String(page),
    });
    // пустой запрос = топ без поиска: relevance без q Wallhaven не принимает
    if (query) params.set("q", query);

    const data = await cached<WhResponse>(`wh:${query}:${page}`, async () => {
      const res = await fetch(`https://wallhaven.cc/api/v1/search?${params}`, {
        headers: UA,
        signal: AbortSignal.timeout(12000),
      });
      if (!res.ok) throw new Error(`wallhaven ${res.status}`);
      return (await res.json()) as WhResponse;
    });

    const walls = data.data ?? [];
    if (walls.length === 0) return [];
    // Потолок разрешения вместо параметра atleast: тот при поиске по слову
    // отсекает почти всё, а размер и так приходит в ответе.
    const big = walls.filter((w) => (w.dimension_x ?? 0) >= 1600);
    const pool = big.length >= count ? big : walls;
    // страница API отдаёт 24 записи — сдвигаем окно, чтобы лента не повторялась
    const start = ((page - 1) * count) % Math.max(pool.length - count, 1);
    return pool
      .slice(start, start + count)
      .map((w) => whPinFrom(w, category))
      .filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}

// Деталь по id: /api/v1/w/<id> отдаёт data объектом, а не массивом.
export async function getWallhavenPin(id: string): Promise<Pin | undefined> {
  try {
    const data = await cached<WhSingle>(`wh-id:${id}`, async () => {
      const res = await fetch(`https://wallhaven.cc/api/v1/w/${id}`, {
        headers: UA,
        signal: AbortSignal.timeout(12000),
      });
      if (!res.ok) throw new Error(`wallhaven ${res.status}`);
      return (await res.json()) as WhSingle;
    });
    const w = data.data;
    return w ? (whPinFrom(w, "Обои") ?? undefined) : undefined;
  } catch {
    return undefined;
  }
}
