// Поиск по фото: картинка запроса → вектор → ближайшие пины в том же
// пространстве.
//
// Локальный ruCLIP (backend/local_embed) кодирует картинку сам: vision-башня
// даёт тот же 512-мерный вектор, что и при индексации, поэтому сравнение идёт
// картинка↔картинка, без описания словами и без второго платного вызова.
//
// В режиме EMBED_BACKEND=api (legacy) остаётся прежний путь: шлюз принимает в
// /v1/embeddings только строки и data-URL токенизирует как текст. Там картинка
// переводится в слова vision-моделью, и уже описание ищется в текстовом индексе.

import type { Pin } from "@/lib/pin";
import {
  embedImage,
  embedTexts,
  embeddingsEnabled,
  imageBytesToDataUrl,
  localEmbeddings,
} from "@/lib/server/providers/embeddings";
import { captionImage, visionEnabled } from "@/lib/server/providers/vision";
import { loadStore, searchVectors } from "@/lib/server/vector-store";
import { sniffImageType } from "@/lib/server/img-proxy";
import { backendJson } from "@/lib/server/backend";

// Разумный потолок для фотографии с телефона: больше — уже не «найти похожее»,
// а загрузка альбома.
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024;

// Порог близости: шкала — для ЦЕНТРИРОВАННЫХ векторов (STORE_VERSION 4).
// Верные соседи картинка↔картинка сидят примерно в 0.15–0.35, несвязанные —
// около нуля. Переопределяется SEARCH_IMAGE_MIN_SCORE.
const MIN_SCORE = Number(process.env.SEARCH_IMAGE_MIN_SCORE ?? 0.15);
// Без центрирования (в индексе меньше двух картинок — среднее не посчитать)
// шкала сырая: несвязанные фото дают ~0.4, копии одного фото — 0.94+.
const MIN_SCORE_RAW = Number(process.env.SEARCH_IMAGE_MIN_SCORE_RAW ?? 0.8);
// Кросс-пара «картинка ↔ текст» живёт на более низкой шкале: верное
// совпадение ~0.07 при шуме 0.02 (см. backend/pins.py).
const CROSS_MIN_SCORE = Number(process.env.SEARCH_IMAGE_CROSS_MIN_SCORE ?? 0.05);
const CROSS_MIN_SCORE_RAW = Number(process.env.SEARCH_IMAGE_CROSS_MIN_SCORE_RAW ?? 0.25);
// У текстовых эмбеддингов шлюза шкала была заметно ниже.
const MIN_SCORE_REMOTE = 0.2;

export type PhotoSearchOutcome =
  | { status: "ok"; pins: Pin[]; indexed: number; caption: string; vector: number[] }
  | { status: "no-key" }
  | { status: "empty-index" }
  | { status: "bad-image" }
  | { status: "too-large" }
  | { status: "upstream-failed"; message: string };

/** Тип по сигнатуре байтов, а не по заголовку запроса: браузер шлёт что угодно. */
function detectMime(bytes: Uint8Array): string | null {
  return sniffImageType(bytes);
}

/**
 * Живые карточки из БД. Индекс хранит только снимок пина: после удаления,
 * скрытия или e2e-очистки в нём остаются «пины-призраки» с битыми файлами.
 * Поэтому выдачу собираем по id из бэкенда (GET /api/pin/{id} отдаёт только
 * опубликованные и нескрытые) и ограничиваем уже после проверки видимости.
 */
async function hydratePins(ids: string[], limit: number): Promise<Pin[]> {
  const out: Pin[] = [];
  const seen = new Set<string>();
  for (const id of ids) {
    if (out.length >= limit) break;
    if (seen.has(id)) continue;
    seen.add(id);
    const pin = await backendJson<Pin>(`/api/pin/${encodeURIComponent(id)}`, { timeoutMs: 1500 });
    if (pin && pin.id === id && (!pin.status || pin.status === "published")) out.push(pin);
  }
  return out;
}

export async function searchByPhoto(bytes: Uint8Array, limit = 24): Promise<PhotoSearchOutcome> {
  // Сначала сам файл: «это не картинка» — ошибка клиента при любой
  // конфигурации сервера.
  if (bytes.length === 0) return { status: "bad-image" };
  if (bytes.length > MAX_PHOTO_BYTES) return { status: "too-large" };

  const mime = detectMime(bytes);
  if (!mime) return { status: "bad-image" };

  const local = localEmbeddings();
  if (!embeddingsEnabled()) return { status: "no-key" };
  if (!local && !visionEnabled()) return { status: "no-key" };

  const store = await loadStore();
  if (store.items.length === 0) return { status: "empty-index" };

  const dataUrl = imageBytesToDataUrl(bytes, mime);
  let vector: number[] | null = null;
  let caption = "";
  try {
    if (local) {
      vector = await embedImage(dataUrl);
    } else {
      // Два платных вызова подряд: описание картинки, затем вектор описания.
      caption = await captionImage(dataUrl);
      const vectors = await embedTexts([caption]);
      vector = vectors?.[0] ?? null;
    }
  } catch (err) {
    return { status: "upstream-failed", message: String(err).slice(0, 200) };
  }
  if (!vector) return { status: "no-key" };

  const indexed = new Set(store.items.map((it) => it.pin.id)).size;
  // Берём с запасом: часть кандидатов отсеется проверкой видимости в БД.
  const pool = Math.max(limit * 3, 24);
  const ordered: Array<{ id: string; score: number }> = [];
  const pushHits = (hits: Array<{ pin: Pin; score: number }>) => {
    for (const h of hits) ordered.push({ id: h.pin.id, score: h.score });
  };

  if (local) {
    const hasImageMean = Boolean(store.means?.image?.length);
    const hasTextMean = Boolean(store.means?.text?.length);
    // 1) Картинка ↔ картинка — основная выдача. Запрос центрируется
    // mean.image, как и image-векторы индекса.
    const imageHits = await searchVectors(vector, pool, undefined, "image", {
      kinds: ["image"],
      minScore: hasImageMean ? MIN_SCORE : MIN_SCORE_RAW,
    });
    // 2) Картинка ↔ текст — отдельная шкала и отдельный порог. Запрос
    // центрируется mean.text, как и text-векторы индекса: сравнение остаётся
    // в одном сдвинутом пространстве.
    const textHits = await searchVectors(vector, pool, undefined, "text", {
      kinds: ["text"],
      minScore: hasTextMean ? CROSS_MIN_SCORE : CROSS_MIN_SCORE_RAW,
    });
    pushHits(imageHits);
    pushHits(textHits);
  } else {
    const hits = await searchVectors(vector, pool, undefined, "text", {
      minScore: MIN_SCORE_REMOTE,
    });
    pushHits(hits);
  }

  const ids = [...new Set(ordered.map((h) => h.id))];
  const pins = await hydratePins(ids, limit);
  return {
    status: "ok",
    pins,
    // Пинов, а не векторов: один пин лежит в индексе и текстом, и описанием
    // его картинки.
    indexed,
    // Локально описания нет — картинка сравнивается напрямую.
    caption,
    vector,
  };
}
