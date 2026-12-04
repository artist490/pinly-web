// xkcd: научный юмор и комиксы. Отдаёт картинку, заголовок и alt-текст —
// именно alt несёт шутку, поэтому он идёт в описание пина.
//
// API без ключа: /info.0.json — последний комикс, /{num}/info.0.json — любой
// другой. Картинки лежат на imgs.xkcd.com (см. img-proxy.ts).

import { cached } from "@/lib/server/providers/cache";
import type { Pin } from "@/lib/pin";
import { UA } from "@/lib/server/providers/ua";

type XkcdComic = {
  num: number;
  title: string;
  alt?: string;
  img?: string;
  year?: string;
  month?: string;
  day?: string;
  safe_title?: string;
};

async function fetchComic(num: number): Promise<XkcdComic> {
  // последний комикс живёт по отдельному адресу; у #404 его нет намеренно
  const path = num > 0 ? `${num}/info.0.json` : "info.0.json";
  return cached<XkcdComic>(`xkcd:${num}`, async () => {
    const res = await fetch(`https://xkcd.com/${path}`, {
      headers: UA,
      signal: AbortSignal.timeout(12000),
    });
    if (!res.ok) throw new Error(`xkcd ${res.status}`);
    return (await res.json()) as XkcdComic;
  });
}

function xkcdPinFrom(c: XkcdComic, category: string): Pin | null {
  if (!c.img) return null;
  return {
    id: `xkcd-${c.num}`,
    title: (c.safe_title || c.title || `Комикс #${c.num}`).slice(0, 120),
    description: (c.alt || "").slice(0, 300),
    category,
    tags: ["комикс", "юмор"],
    author: "xkcd",
    // точных размеров API не отдаёт; пропорция комиксов близка к квадрату,
    // поэтому карточка не разъезжается заметно
    width: 740,
    height: 740,
    seed: String(c.num),
    likes: 0,
    sourceUrl: c.img,
    pageUrl: `https://xkcd.com/${c.num}/`,
    license: "CC BY-NC 2.5",
    provider: "xkcd",
  };
}

export async function xkcdPins(page: number, count = 6): Promise<Pin[]> {
  try {
    const latest = await fetchComic(0);
    const top = latest.num;
    if (!top) return [];

    // Комиксы берём с конца и назад: свежие понятнее, а глубина архива
    // (3000+) нужна только для того, чтобы страницы не повторялись.
    const step = (page - 1) * count;
    const numbers = Array.from({ length: count }, (_, i) => top - step - i).filter(
      // #404 отсутствует в API и вернул бы ошибку
      (n) => n > 0 && n !== 404,
    );
    const comics = await Promise.all(numbers.map((n) => fetchComic(n).catch(() => null)));
    return comics
      .filter((c): c is XkcdComic => c !== null)
      .map((c) => xkcdPinFrom(c, "Мемы"))
      .filter((p): p is Pin => p !== null);
  } catch {
    return [];
  }
}

export async function getXkcdPin(id: string): Promise<Pin | undefined> {
  const num = Number(id);
  if (!Number.isFinite(num)) return undefined;
  try {
    const comic = await fetchComic(num);
    return xkcdPinFrom(comic, "Мемы") ?? undefined;
  } catch {
    return undefined;
  }
}
