// Эмбеддинги: локальный ruCLIP (Python-бэкенд) или внешний шлюз (legacy).
//
// Бэкенд выбирается EMBED_BACKEND:
//   local (по умолчанию) — ruCLIP ViT-B/32-224 на CPU внутри FastAPI
//                          (backend/local_embed), ни ключа, ни сети;
//   api                  — прежний путь через routerai.ru (нужен EMBED_API_KEY).
//
// Node сам модель не считает: он ходит на внутренний API /api/embeddings/*
// (backend/routers/embeddings.py), который доступен только с этой машины.
// Публичный интерфейс не изменился, поэтому лента, поиск по фото и индексатор
// работают без правок.
//
// Настройки для local:
//   EMBED_MODEL      — по умолчанию local-ruclip-b32-int8
//   EMBED_DIMENSIONS — по умолчанию 512
//   EMBED_BACKEND    — local | api
//
// ВАЖНО: векторы разных моделей несовместимы для косинуса. Хранилище помнит
// имя модели (см. vector-store.ts), при смене нужна переиндексация
// `npm run index`. Имя EMBED_MODEL должно совпадать с тем, что отдаёт Python
// (backend/embeddings.py, embed_model()), иначе индекс будет считаться чужим.
//
// В режиме api формат запроса с картинкой подбирался перебором: шлюз принимает
// в /embeddings только строки, поэтому там картинка шла через описание от
// vision-модели. Локальный ruCLIP кодирует картинку сам — перебор не нужен.

import { BACKEND_URL } from "@/lib/server/backend";
import { cached } from "@/lib/server/providers/cache";
import {
  imageRequests,
  parseVectors,
  TASK_QUERY,
  textBody,
  toDataUrl,
} from "@/lib/server/providers/embeddings-wire.mjs";

const MODE = (process.env.EMBED_BACKEND ?? "").trim().toLowerCase();
const LOCAL_MODE = MODE !== "api" && MODE !== "routerai" && MODE !== "remote";

const BASE_URL =
  process.env.EMBED_BASE_URL ?? process.env.VOYAGE_BASE_URL ?? "https://routerai.ru/api/v1";
const LOCAL_MODEL = process.env.EMBED_MODEL ?? "local-ruclip-b32-int8";
const LOCAL_DIM = Number(process.env.EMBED_DIMENSIONS ?? 512);
const MODEL = LOCAL_MODE ? LOCAL_MODEL : process.env.EMBED_MODEL ?? "cohere/embed-5-fast";
const DIMENSIONS = LOCAL_MODE ? LOCAL_DIM : Number(process.env.EMBED_DIMENSIONS ?? 1024);
const API_KEY = process.env.EMBED_API_KEY ?? process.env.VOYAGE_API_KEY;
const TIMEOUT_MS = 30_000;
// Батч из 32 текстов на CPU занимает секунды: 30 с не хватает на прогреве.
const LOCAL_TIMEOUT_MS = 120_000;

export type EmbeddingModel = { name: string; dim: number };

/** Что сейчас проиндексировано — нужно хранилищу, чтобы не смешивать векторы. */
export const EMBEDDING_MODEL: EmbeddingModel = { name: MODEL, dim: DIMENSIONS };

export function embeddingsEnabled(): boolean {
  return LOCAL_MODE ? true : Boolean(API_KEY);
}

/** Локальный ruCLIP кодирует картинку сам, шлюзу это не удавалось. */
export function localEmbeddings(): boolean {
  return LOCAL_MODE;
}

// ── локальный бэкенд ─────────────────────────────────────────────────────

function localHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const headers: Record<string, string> = { ...extra };
  const token = process.env.PINLY_EMBED_TOKEN;
  if (token) headers["x-pinly-embed"] = token;
  return headers;
}

async function localError(res: Response, path: string): Promise<Error> {
  const detail = (await res.text().catch(() => "")).slice(0, 200);
  return new Error(`локальные векторы: ${path} ${res.status}: ${detail}`);
}

async function localTexts(texts: string[]): Promise<number[][]> {
  const res = await fetch(`${BACKEND_URL}/api/embeddings/text`, {
    method: "POST",
    headers: localHeaders({ "content-type": "application/json" }),
    body: JSON.stringify({ texts }),
    signal: AbortSignal.timeout(LOCAL_TIMEOUT_MS),
  });
  if (!res.ok) throw await localError(res, "/api/embeddings/text");
  const payload = (await res.json()) as { vectors?: number[][] };
  const vectors = payload.vectors ?? [];
  if (vectors.length !== texts.length) {
    throw new Error(`локальные векторы: вернулось ${vectors.length} из ${texts.length}`);
  }
  return vectors;
}

/** data-URL → байты: локальный API принимает файл, как его прислал человек. */
function dataUrlBytes(dataUrl: string): { bytes: Uint8Array; mime: string } {
  const match = /^data:([^;,]+)(;base64)?,([\s\S]*)$/.exec(dataUrl);
  if (!match) throw new Error("не data-URL");
  const [, mime, base64, rest] = match;
  if (!base64) return { bytes: new TextEncoder().encode(decodeURIComponent(rest)), mime };
  const binary = atob(rest);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return { bytes, mime };
}

async function localImage(dataUrl: string): Promise<number[]> {
  const { bytes, mime } = dataUrlBytes(dataUrl);
  const form = new FormData();
  form.append("file", new Blob([bytes as BlobPart], { type: mime }), "image");
  const res = await fetch(`${BACKEND_URL}/api/embeddings/image`, {
    method: "POST",
    headers: localHeaders(),
    body: form,
    signal: AbortSignal.timeout(LOCAL_TIMEOUT_MS),
  });
  if (!res.ok) throw await localError(res, "/api/embeddings/image");
  const payload = (await res.json()) as { vector?: number[] };
  if (!payload.vector) throw new Error("локальные векторы: пустой вектор картинки");
  return payload.vector;
}

// ── внешний шлюз (legacy, EMBED_BACKEND=api) ─────────────────────────────

/** Ответ провайдера с кодом статуса: по 400 выбирают другой формат запроса. */
class EmbeddingsError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

function headers(): Record<string, string> {
  return { Authorization: `Bearer ${API_KEY}`, "Content-Type": "application/json" };
}

async function post(path: string, body: unknown): Promise<unknown> {
  const res = await fetch(`${BASE_URL}${path}`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!res.ok) {
    const detail = (await res.text().catch(() => "")).slice(0, 200);
    throw new EmbeddingsError(res.status, `${path} ${res.status}: ${detail}`);
  }
  return res.json();
}

// Роль запроса разделяет запрос и документ: одна и та же строка в разных ролях
// даёт разные векторы, и без этого косинус «запрос ↔ пин» теряет точность.
// Индексатор передаёт search_document (см. embedTexts), а живой поиск по слову —
// search_query. Локальный ruCLIP ролей не знает: у него один энкодер на всё.
async function callText(
  input: string[],
  withDimensions: boolean,
  task?: string,
): Promise<number[][]> {
  const payload = await post(
    "/embeddings",
    textBody(MODEL, input, DIMENSIONS, withDimensions, task),
  );
  return parseVectors(payload, input.length, DIMENSIONS) as number[][];
}

async function embedTextInput(input: string[], task?: string): Promise<number[][]> {
  try {
    return await callText(input, true, task);
  } catch (err) {
    // часть провайдеров не знает dimensions или input_type — режем вектор сами
    if (!(err instanceof EmbeddingsError) || err.status !== 400) throw err;
    return callText(input, false);
  }
}

// ── картинки в режиме api: форматы перебирает проводка ───────────────────

let workingFormat: string | null = null;
/** Принят ли хоть один формат, где картинка кодируется как картинка. */
let imageFormatWorks = false;

/** Отличить «картинка кодируется» от «data-URL ушёл текстом». */
export function imageEmbeddingsWork(): boolean {
  return LOCAL_MODE || imageFormatWorks;
}

/**
 * Эмбеддинги картинок по data-URL. Локально — vision-башня ruCLIP напрямую
 * (по одной: файл уходит в multipart, батч даёт мало). В режиме api формат
 * запроса подбирается: первый успешный запоминается, остальные не дёргаются.
 */
export async function embedImageDataUrls(
  urls: string[],
  task: string = TASK_QUERY,
): Promise<number[][]> {
  if (!embeddingsEnabled()) throw new Error("локальные векторы выключены");
  if (LOCAL_MODE) {
    const out: number[][] = [];
    for (const url of urls) out.push(await localImage(url));
    return out;
  }

  const requests = imageRequests(MODEL, urls, DIMENSIONS, task);
  const winner = requests.find((r) => r.format === workingFormat);
  const order = winner ? [winner, ...requests.filter((r) => r !== winner)] : requests;
  let lastError: unknown = null;

  for (const request of order) {
    try {
      const payload = await post(request.path, request.body);
      const vectors = parseVectors(payload, urls.length, DIMENSIONS) as number[][];
      if (request.textOnly) {
        lastError = new Error(
          `${request.format} принят, но это текстовый вектор от data-URL — картинка не кодируется`,
        );
        continue;
      }
      if (workingFormat !== request.format) {
        console.info(`[embeddings] формат картинок: ${request.format}`);
        workingFormat = request.format;
        imageFormatWorks = true;
      }
      return vectors;
    } catch (err) {
      lastError = err;
    }
  }
  throw new Error(`ни один формат запроса с картинкой не принят: ${String(lastError)}`);
}

export function imageBytesToDataUrl(bytes: Uint8Array, mime: string): string {
  return toDataUrl(mime, bytes) as string;
}

/** Одна картинка по data-URL — то, что нужно для запроса «найди похожее». */
export async function embedImage(dataUrl: string): Promise<number[] | null> {
  if (!embeddingsEnabled()) return null;
  const [vector] = await embedImageDataUrls([dataUrl]);
  return vector ?? null;
}

// ── кэш батчей ───────────────────────────────────────────────────────────

function hashText(text: string): string {
  // FNV-1a: короткий стабильный ключ кэша
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(36);
}

// Эмбеддинги текстов с кэшем: повторный запуск индексатора не пересчитывает
// тот же состав батча. В ключе — модель, размерность и задача: векторы
// query и passage одной строки разные, и общий ключ подменил бы один другим.
export async function embedTexts(
  texts: string[],
  task: string = TASK_QUERY,
): Promise<number[][] | null> {
  if (!embeddingsEnabled()) return null;
  const results: number[][] = new Array(texts.length);

  for (let i = 0; i < texts.length; i += 32) {
    const batch = texts.slice(i, i + 32);
    const batchKey = `emb-batch:${MODEL}:${DIMENSIONS}:${task}:${hashText(batch.join("\u0000"))}`;
    const vectors = await cached(batchKey, () =>
      LOCAL_MODE ? localTexts(batch) : embedTextInput(batch, task),
    );
    batch.forEach((_, j) => {
      results[i + j] = vectors[j];
    });
  }
  return results;
}

/** Что именно сейчас настроено — показывают диагностика и probe-скрипт. */
export function embeddingConfig(): EmbeddingModel & {
  baseUrl: string;
  enabled: boolean;
  backend: string;
} {
  return {
    ...EMBEDDING_MODEL,
    baseUrl: LOCAL_MODE ? BACKEND_URL : BASE_URL,
    enabled: embeddingsEnabled(),
    backend: LOCAL_MODE ? "local" : "api",
  };
}
