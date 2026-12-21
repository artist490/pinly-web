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
  featured_media?: number;
};

type WpMediaSize = { width?: number; height?: number; source_url?: string };

type WpMedia = {
  source_url?: string;
  width?: number;
  height?: number;
  media_details?: {
    width?: number;
    height?: number;
    sizes?: Record<string, WpMediaSize>;
  };
};

const WP_API = "https://wordpress.org/photos/wp-json/wp/v2/photos";
const WP_MEDIA_API = "https://wordpress.org/photos/wp-json/wp/v2/media";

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

// Размеры миниатюры из её URL: …-225x300.jpeg → 225×300.
function thumbSize(thumb: string): { url: string; width: number; height: number } | null {
  const m = thumb.match(/^(https:\/\/pd\.w\.org\/.+-)(\d+)x(\d+)(\.\w+)$/);
  if (!m) return null;
  const width = Number(m[2]);
  const height = Number(m[3]);
  if (!width || !height) return null;
  return { url: thumb, width, height };
}

// Целевая ширина превью карточки ленты на retina (5 колонок ~ 330 px).
// Реальные размеры WP Photo Directory у каждого фото свои: у части нет
// варианта -1024x… (404), а URL, собранный из пропорций миниатюры, расходится
// с фактическим именем файла на пару пикселей по высоте и тоже даёт 404.
// Поэтому берём точные размеры из wp/v2/media, а не угадываем URL.
const TARGET_WIDTH = 1024;

function pickSize(media: WpMedia): { url: string; width: number; height: number } | null {
  const sizes = media.media_details?.sizes ?? {};
  const candidates: Array<{ url: string; width: number; height: number }> = [];
  for (const s of Object.values(sizes)) {
    if (s?.source_url && s.width && s.height) {
      candidates.push({ url: s.source_url, width: s.width, height: s.height });
    }
  }
  if (media.source_url && media.width && media.height) {
    candidates.push({ url: media.source_url, width: media.width, height: media.height });
  }
  if (candidates.length === 0) return null;

  // Берём самый широкий из вариантов до TARGET_WIDTH; если таких нет —
  // ближайший крупный вариант, но не квадратную «thumbnail» 150×150.
  const wide = candidates.filter((c) => c.width >= 640);
  if (wide.length > 0) {
    const within = wide.filter((c) => c.width <= TARGET_WIDTH);
    if (within.length > 0) return within.reduce((a, b) => (b.width > a.width ? b : a));
    return wide.reduce((a, b) => (b.width < a.width ? b : a));
  }
  return candidates.reduce((a, b) => (b.width > a.width ? b : a));
}

async function resolveImage(p: WpPhoto): Promise<{ url: string; width: number; height: number } | null> {
  const thumb = p["photo-thumbnail-url"];
  // Запасной вариант — сама миниатюра из списка: маленькая картинка лучше,
  // чем битая ячейка и дыра в masonry-сетке.
  const fallback = thumb ? thumbSize(thumb) : null;
  if (!p.featured_media) return fallback;
  try {
    const media = await cached<WpMedia>(`wpp-media:${p.featured_media}`, async () => {
      const res = await fetch(`${WP_MEDIA_API}/${p.featured_media}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`wordpress media ${res.status}`);
      return (await res.json()) as WpMedia;
    });
    return pickSize(media) ?? fallback;
  } catch {
    return fallback;
  }
}

async function wpPinFrom(p: WpPhoto, category: string): Promise<Pin | null> {
  const img = await resolveImage(p);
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
    return (await wpPinFrom(photo, "идеи")) ?? undefined;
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
    const pins = await Promise.all(
      (Array.isArray(list) ? list : []).map((p) => wpPinFrom(p, category)),
    );
    return pins.filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}
