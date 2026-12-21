// WordPress Photo Directory: ~48 тыс. бесплатных фото под CC0.
// API — обычный WP REST, ключ не нужен; картинки на pd.w.org.

import { cached } from "@/lib/server/providers/cache";
import type { Pin } from "@/lib/pin";

type WpPhoto = {
  id: number;
  link?: string;
  title?: { rendered?: string };
  content?: { rendered?: string };
  "photo-thumbnail-url"?: string;
};

const WP_API = "https://wordpress.org/photos/wp-json/wp/v2/photos";

const ENTITIES: Record<string, string> = {
  "&hellip;": "…",
  "&#8230;": "…",
  "&amp;": "&",
  "&quot;": "\"",
  "&#8217;": "'",
  "&#8216;": "'",
  "&nbsp;": " ",
};

function decode(value: string): string {
  return value
    .replace(/&[a-z0-9#]+;/gi, (m) => ENTITIES[m.toLowerCase()] ?? m)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

// Превью API отдаёт размером 300px; рядом на том же CDN лежат большие
// варианты (1024px), их и берём — карточке ленты нужно ~730px на retina.
function sizedImage(thumb: string): { url: string; width: number; height: number } | null {
  const m = thumb.match(/^(https:\/\/pd\.w\.org\/.+-)(\d+)x(\d+)(\.\w+)$/);
  if (!m) return null;
  const tw = Number(m[2]);
  const th = Number(m[3]);
  if (!tw || !th) return null;
  const width = 1024;
  return {
    url: `${m[1]}${width}x${Math.round((width * th) / tw)}${m[4]}`,
    width,
    height: Math.max(200, Math.round((width * th) / tw)),
  };
}

function wpPinFrom(p: WpPhoto, category: string): Pin | null {
  const thumb = p["photo-thumbnail-url"];
  if (!thumb) return null;
  const img = sizedImage(thumb);
  if (!img) return null;
  return {
    id: `wpp-${p.id}`,
    title: (decode(p.title?.rendered ?? "") || "Фото из WordPress Photo Directory").slice(0, 120),
    description: decode(p.content?.rendered ?? "").slice(0, 300),
    category,
    tags: [],
    author: "WordPress Photo Directory",
    width: img.width,
    height: img.height,
    seed: String(p.id),
    likes: 0,
    sourceUrl: img.url,
    pageUrl: p.link,
    license: "CC0",
    provider: "wordpress photos",
  };
}

export async function getWordpressPhotoPin(id: string): Promise<Pin | undefined> {
  try {
    const photo = await cached<WpPhoto>(`wpp-id:${id}`, async () => {
      const res = await fetch(`${WP_API}/${encodeURIComponent(id)}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`wordpress photos ${res.status}`);
      return (await res.json()) as WpPhoto;
    });
    return wpPinFrom(photo, "идеи") ?? undefined;
  } catch {
    return undefined;
  }
}

export async function wordpressPhotoPins(
  query: string,
  category: string,
  page: number,
  count = 4,
): Promise<Pin[]> {
  try {
    const params = new URLSearchParams({
      per_page: String(count),
      page: String(page),
    });
    if (query.trim()) params.set("search", query.trim());
    const list = await cached<WpPhoto[]>(`wpp:${query}:${page}:${count}`, async () => {
      const res = await fetch(`${WP_API}?${params}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`wordpress photos ${res.status}`);
      return (await res.json()) as WpPhoto[];
    });
    return (Array.isArray(list) ? list : [])
      .map((p) => wpPinFrom(p, category))
      .filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}
