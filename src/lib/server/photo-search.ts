// Поиск по фото: картинка запроса → вектор → ближайшие пины в том же
// пространстве.
//
// Локальный ruCLIP (backend/local_embed) кодирует картинку сам: vision-башня
// даёт тот же 512-мерный вектор, что и при индексации, поэтому сравнение идёт
// картинка↔картинка, без описания словами и без второго платного вызова.
//
// В режиме EMBED_BACKEND=api (legacy) остаётся прежний путь: шлюз принимает в
// /v1/embeddings только строки и data-URL токенизирует как текст (проверено на
// cohere/embed-5-fast, voyage-multimodal-3.5, titan-embed-image-v1: косинус
// «картинка ↔ та же строка текстом» = 1.0). Там картинка переводится в слова
// vision-моделью, и уже описание ищется в текстовом индексе.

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

// Разумный потолок для фотографии с телефона: больше — уже не «найти похожее»,
// а загрузка альбома.
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024;

// Порог близости: без него «похожие» выдают мусор с хвоста распределения,
// когда в индексе нет ничего годного.
//
// Шкала — для ЦЕНТРИРОВАННЫХ векторов (STORE_VERSION 4). Измерено на
// загрузках проекта: несвязанные картинки до центрирования давали медиану
// 0.42 (то есть половина шума проходила бы любой низкий порог), после
// вычитания среднего масштаб сжался: верная пара цвет-текст = 0.07 при шуме
// 0.02, то есть картинки-родственники сидят примерно в 0.15–0.35.
// Переопределяется SEARCH_IMAGE_MIN_SCORE — порог уточняется по живой ленте.
const MIN_SCORE = Number(process.env.SEARCH_IMAGE_MIN_SCORE ?? 0.15);
// Без центрирования (в индексе меньше двух картинок — среднее не посчитать)
// шкала сырая: у ruCLIP несвязанные фото дают ~0.4, а копии одного фото
// (ресайз/пережатие) — 0.94+. Порог 0.15 здесь пропускал бы всё подряд.
const MIN_SCORE_RAW = Number(process.env.SEARCH_IMAGE_MIN_SCORE_RAW ?? 0.8);
// У текстовых эмбеддингов шлюза шкала была заметно ниже.
const MIN_SCORE_REMOTE = 0.2;

export type PhotoSearchOutcome =
  | { status: "ok"; pins: Pin[]; indexed: number; caption: string }
  | { status: "no-key" }
  | { status: "empty-index" }
  | { status: "bad-image" }
  | { status: "too-large" }
  | { status: "upstream-failed"; message: string };

/** Тип по сигнатуре байтов, а не по заголовку запроса: браузер шлёт что угодно. */
function detectMime(bytes: Uint8Array): string | null {
  return sniffImageType(bytes);
}

export async function searchByPhoto(bytes: Uint8Array, limit = 24): Promise<PhotoSearchOutcome> {
  // Сначала сам файл: «это не картинка» — ошибка клиента при любой
  // конфигурации сервера. Иначе без модели любой мусор давал бы 503, и
  // человек никогда не узнал бы, что дело в файле.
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

  // queryKind=image: запрос центрируется средним картинных векторов индекса.
  const hits = await searchVectors(vector, limit, undefined, "image");
  const minScore = local
    ? store.means?.image
      ? MIN_SCORE
      : MIN_SCORE_RAW
    : MIN_SCORE_REMOTE;
  return {
    status: "ok",
    pins: hits
      .filter((h) => h.score >= minScore)
      // снимок карточки в индексе мог устареть (статус processing/rejected):
      // в выдаче — только опубликованные
      .filter((h) => !h.pin.status || h.pin.status === "published")
      .map((h) => h.pin),
    // Пинов, а не векторов: один пин лежит в индексе и текстом, и описанием
    // его картинки.
    indexed: new Set(store.items.map((it) => it.pin.id)).size,
    // Локально описания нет — картинка сравнивается напрямую.
    caption,
  };
}
