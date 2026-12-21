// NASA images: космос и наука, public domain, без ключа.
// Картинки — images-assets.nasa.gov, ссылки на ~medium есть прямо в ответе поиска.

import { cached } from "@/lib/server/providers/cache";
import type { Pin } from "@/lib/pin";

type NasaData = {
  nasa_id?: string;
  title?: string;
  description?: string;
  keywords?: string[];
  center?: string;
  date_created?: string;
  secondary_creator?: string;
};
type NasaLink = { href?: string; rel?: string; render?: string; width?: number; height?: number };
type NasaItem = { href?: string; data?: NasaData[]; links?: NasaLink[] };
type NasaSearch = { collection?: { items?: NasaItem[] } };

const NASA_API = "https://images-api.nasa.gov/search";

function nasaPinFrom(item: NasaItem, category: string): Pin | null {
  const data = item.data?.[0];
  const nasaId = data?.nasa_id;
  if (!nasaId) return null;
  const links = item.links ?? [];
  const pick =
    links.find((l) => /~medium\.\w+$/.test(l.href ?? "")) ??
    links.find((l) => /~small\.\w+$/.test(l.href ?? "")) ??
    links.find((l) => /~(orig|large)\.\w+$/.test(l.href ?? "")) ??
    links[0];
  const url = pick?.href;
  if (!url) return null;
  const width = pick?.width && pick.width > 0 ? pick.width : 1200;
  const height = pick?.height && pick.height > 0 ? pick.height : 800;
  const tags = (data?.keywords ?? [])
    .filter(Boolean)
    .slice(0, 6)
    .map((k) => k.toLowerCase().slice(0, 24));
  return {
    id: `nasa-${nasaId}`,
    title: (data?.title || "NASA").slice(0, 120),
    description: (data?.description || "").slice(0, 300),
    category,
    tags,
    author: (data?.secondary_creator || data?.center || "NASA").slice(0, 80),
    width,
    height,
    seed: nasaId,
    likes: 0,
    sourceUrl: url,
    pageUrl: `https://images.nasa.gov/details/${nasaId}`,
    license: "Public domain (NASA)",
    provider: "NASA",
  };
}

export async function getNasaPin(id: string): Promise<Pin | undefined> {
  try {
    const params = new URLSearchParams({ nasa_id: id, media_type: "image" });
    const data = await cached<NasaSearch>(`nasa-id:${id}`, async () => {
      const res = await fetch(`${NASA_API}?${params}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`nasa ${res.status}`);
      return (await res.json()) as NasaSearch;
    });
    for (const item of data.collection?.items ?? []) {
      const pin = nasaPinFrom(item, "Космос");
      if (pin) return pin;
    }
    return undefined;
  } catch {
    return undefined;
  }
}

export async function nasaPins(
  query: string,
  category: string,
  page: number,
  count = 6,
): Promise<Pin[]> {
  try {
    const params = new URLSearchParams({
      q: query,
      media_type: "image",
      page_size: String(count),
      page: String(page),
    });
    const data = await cached<NasaSearch>(`nasa:${query}:${page}:${count}`, async () => {
      const res = await fetch(`${NASA_API}?${params}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`nasa ${res.status}`);
      return (await res.json()) as NasaSearch;
    });
    return (data.collection?.items ?? [])
      .map((item) => nasaPinFrom(item, category))
      .filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}
