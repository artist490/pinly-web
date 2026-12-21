// iNaturalist: наблюдения за природой. API без ключа, фото лежат в открытом
// S3-бакете. Лицензия у КАЖДОГО фото своя: фильтр по наблюдению пропускал
// cc-by-nc, поэтому проверяем license_code каждого фото.

import { cached } from "@/lib/server/providers/cache";
import type { Pin } from "@/lib/pin";

type INatPhoto = {
  id?: number;
  license_code?: string | null;
  url?: string;
  original_dimensions?: { width?: number; height?: number };
};
type INatObservation = {
  id: number;
  place_guess?: string;
  observed_on?: string;
  species_guess?: string;
  taxon?: { name?: string; preferred_common_name?: string };
  user?: { name?: string; login?: string };
  photos?: INatPhoto[];
};
type INatList = { results?: INatObservation[] };

const INAT_API = "https://api.inaturalist.org/v1/observations";
const ALLOWED_LICENSES = new Set(["cc0", "cc-by", "cc-by-sa"]);
const LICENSE_LABELS: Record<string, string> = {
  cc0: "CC0",
  "cc-by": "CC BY 4.0",
  "cc-by-sa": "CC BY-SA 4.0",
};

function inatPinFrom(o: INatObservation, category: string): Pin | null {
  const photo = (o.photos ?? []).find(
    (p) => p.license_code && ALLOWED_LICENSES.has(p.license_code) && p.url,
  );
  const licenseCode = photo?.license_code ?? "";
  if (!photo?.url || !licenseCode) return null;
  const url = photo.url.replace(/\/square\./, "/large.");
  const width = photo.original_dimensions?.width || 1000;
  const height = photo.original_dimensions?.height || 750;
  const common = o.taxon?.preferred_common_name || o.species_guess || "";
  const latin = o.taxon?.name || "";
  const title = common && latin ? `${common} (${latin})` : common || latin || "Наблюдение за природой";
  return {
    id: `inat-${o.id}`,
    title: title.slice(0, 120),
    description: [o.place_guess, o.observed_on].filter(Boolean).join(" · ").slice(0, 300),
    category,
    tags: latin ? [latin.toLowerCase().slice(0, 24)] : [],
    author: (o.user?.name || o.user?.login || "iNaturalist").slice(0, 80),
    width: Math.max(width, 1),
    height: Math.max(height, 1),
    seed: String(o.id),
    likes: 0,
    sourceUrl: url,
    pageUrl: `https://www.inaturalist.org/observations/${o.id}`,
    license: LICENSE_LABELS[licenseCode] ?? licenseCode,
    provider: "iNaturalist",
  };
}

export async function getInaturalistPin(id: string): Promise<Pin | undefined> {
  try {
    const data = await cached<INatList>(`inat-id:${id}`, async () => {
      const res = await fetch(`${INAT_API}/${encodeURIComponent(id)}`, {
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`inaturalist ${res.status}`);
      return (await res.json()) as INatList;
    });
    const obs = data.results?.[0];
    return obs ? (inatPinFrom(obs, "Природа") ?? undefined) : undefined;
  } catch {
    return undefined;
  }
}

export async function inaturalistPins(
  taxon: string,
  category: string,
  page: number,
  count = 6,
): Promise<Pin[]> {
  try {
    const params = new URLSearchParams({
      photos: "true",
      per_page: String(count),
      page: String(page),
      taxon_name: taxon,
      license_code: "cc0,cc-by,cc-by-sa",
    });
    const data = await cached<INatList>(`inat:${taxon}:${page}:${count}`, async () => {
      const res = await fetch(`${INAT_API}?${params}`, {
        headers: { Accept: "application/json" },
        signal: AbortSignal.timeout(4000),
      });
      if (!res.ok) throw new Error(`inaturalist ${res.status}`);
      return (await res.json()) as INatList;
    });
    return (data.results ?? [])
      .map((o) => inatPinFrom(o, category))
      .filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}
