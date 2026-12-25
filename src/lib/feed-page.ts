// Контракт страницы ленты: один файл без зависимостей от Node и от клиента,
// потому что его видят обе стороны — серверный слой (SSR) и REST-клиент
// (инфинити-скролл). Определения в двух местах неизбежно разъехались бы.

import type { Pin } from "@/lib/pin";

export type FeedPage = {
  pins: Pin[];
  // номер следующей страницы (0-based); null — листать некуда
  nextCursor: number | null;
};

// Поля пина, которые реально нужны карточке ленты (PinCard, SaveControls,
// MediaCarousel). Тяжёлые и нужные только странице пина поля (description,
// tags, author, likes) в ответ ленты не уходят — это меньше JSON в /api/feed
// и меньше RSC-пейлоада первой порции SSR.
const FEED_PIN_FIELDS = [
  "id",
  "title",
  "alt",
  "category",
  "width",
  "height",
  "seed",
  "sourceUrl",
  "pageUrl",
  "license",
  "licenseUrl",
  "provider",
  "saves",
  "slides",
  "reason",
  "status",
  "userId",
  "authorAvatar",
] as const;

export function toFeedPin(pin: Pin): Pin {
  const out: Record<string, unknown> = {};
  for (const key of FEED_PIN_FIELDS) {
    if (pin[key] !== undefined) out[key] = pin[key];
  }
  return out as unknown as Pin;
}

export function trimFeedPage(page: FeedPage): FeedPage {
  return { ...page, pins: page.pins.map(toFeedPin) };
}
