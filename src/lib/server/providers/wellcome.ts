// Wellcome Collection: открытые изображения по медицине, науке и ботанике.
// API без ключа, картинки — через IIIF: размер заказывается прямо в URL.

import { cached } from "@/lib/server/providers/cache";
import type { Pin } from "@/lib/pin";

type WellcomeLicense = { id?: string; label?: string; url?: string };
type WellcomeLocation = { url?: string; license?: WellcomeLicense };
type WellcomeImage = {
  id: string;
  aspectRatio?: number;
  source?: { id?: string; title?: string };
  thumbnail?: { url?: string; license?: WellcomeLicense };
  locations?: WellcomeLocation[];
};
type WellcomeList = { results?: WellcomeImage[] };

const WELLCOME_API = "https://api.wellcomecollection.org/catalogue/v2/images";
const ALLOWED_LICENSES = new Set(["pdm", "cc0", "cc-by", "cc-by-sa"]);
const LICENSE_LABELS: Record<string, string> = {
  pdm: "Public Domain Mark",
  cc0: "CC0",
  "cc-by": "CC BY 4.0",
  "cc-by-sa": "CC BY-SA 4.0",
};

function iiifUrl(infoUrl: string | undefined): string | undefined {
  if (!infoUrl || !/^https:\/\/iiif\.wellcomecollection\.org\/image\//.test(infoUrl)) return undefined;
  return infoUrl.replace(/\/info\.json$/, "/full/800,/0/default.jpg");
}

function wellcomePinFrom(img: WellcomeImage, category: string): Pin | null {
  const loc = img.locations?.[0];
  const licenseId = (loc?.license?.id ?? img.thumbnail?.license?.id ?? "").toLowerCase();
  if (!ALLOWED_LICENSES.has(licenseId)) return null;
  const sourceUrl = iiifUrl(loc?.url ?? img.thumbnail?.url);
  if (!sourceUrl) return null;
  const ratio = img.aspectRatio && img.aspectRatio > 0 ? img.aspectRatio : 0.75;
  const width = 1200;
  const title = (img.source?.title || "Из Wellcome Collection").trim();
  return {
    id: `wel-${img.id}`,
    title: title.slice(0, 120),
    description: "Wellcome Collection",
    category,
    tags: [],
    author: "Wellcome Collection",
    width,
    height: Math.max(300, Math.round(width / ratio)),
    seed: img.id,
    likes: 0,
    sourceUrl,
    pageUrl: img.source?.id
      ? `https://wellcomecollection.org/works/${img.source.id}`
      : "https://wellcomecollection.org/",
    license: LICENSE_LABELS[licenseId] ?? licenseId,
    provider: "wellcome",
  };
}

export async function getWellcomePin(id: string): Promise<Pin | undefined> {
  try {
    const img = await cached<WellcomeImage>(`wel-id:${id}`, async () => {
      const res = await fetch(`${WELLCOME_API}/${encodeURIComponent(id)}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`wellcome ${res.status}`);
      return (await res.json()) as WellcomeImage;
    });
    return wellcomePinFrom(img, "Искусство") ?? undefined;
  } catch {
    return undefined;
  }
}

export async function wellcomePins(
  query: string,
  category: string,
  page: number,
  count = 5,
): Promise<Pin[]> {
  try {
    const params = new URLSearchParams({
      query,
      pageSize: String(count),
      page: String(page),
    });
    const data = await cached<WellcomeList>(`wel:${query}:${page}:${count}`, async () => {
      const res = await fetch(`${WELLCOME_API}?${params}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`wellcome ${res.status}`);
      return (await res.json()) as WellcomeList;
    });
    return (data.results ?? [])
      .map((img) => wellcomePinFrom(img, category))
      .filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}
