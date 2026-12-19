// POST /api/search/image — поиск по фотографии.
//
// Файл принимает multipart, тип определяется по сигнатуре байтов (заголовок
// запроса клиенту не верим), размер ограничен до чтения эмбеддинга. Ключ
// провайдера живёт в env сервера и наружу не отдаётся никогда.

import { NextRequest, NextResponse } from "next/server";
import { localEmbeddings } from "@/lib/server/providers/embeddings";
import { MAX_PHOTO_BYTES, searchByPhoto } from "@/lib/server/photo-search";
import { corsHeaders } from "@/lib/server/cors";
import { SESSION_COOKIE, backendJson, bearerFrom } from "@/lib/server/backend";

const MAX_LIMIT = 60;

// Запас на multipart-обёртку (границы, Content-Disposition, имя файла):
// тело больше MAX_PHOTO_BYTES + запас отклоняем ещё до разбора.
const MULTIPART_OVERHEAD_BYTES = 64 * 1024;
const MAX_BODY_BYTES = MAX_PHOTO_BYTES + MULTIPART_OVERHEAD_BYTES;

// Тексты идут в интерфейс как есть, поэтому по-русски и без жаргона.
const TOO_LARGE_TEXT = `Фото больше ${MAX_PHOTO_BYTES / (1024 * 1024)} МБ.`;
const NO_FILE_TEXT = "Не удалось прочитать файл — попробуйте другой.";

// Локально это не деньги, а процессор: ruCLIP на CPU считает один файл
// ~0.1 с, и десяток одновременных запросов его заметно замедлит. Поэтому
// частоту ограничиваем на всякий случай. Счётчик живёт в памяти процесса и не
// синхронизируется между воркерами: смысл лимита — «не спамь», а не квота
// (так же устроен backend/ratelimit.py).
const WINDOW_MS = 60_000;
const MAX_PER_WINDOW = 20;
// Без доверенного прокси IP клиента недоступен (в Next 16 у NextRequest нет
// адреса соединения), поэтому все запросы шли бы в одну корзину "anon", и
// 20 запросов одного посетителя закрывали бы поиск всем. Для такого случая —
// отдельная, намеренно мягкая общая корзина: она гасит только затяжной флуд.
// Честный per-IP лимит включается PINLY_TRUST_PROXY=1 за своим прокси.
const SHARED_KEY = "shared";
const MAX_PER_WINDOW_SHARED = MAX_PER_WINDOW * 10;
const hits = new Map<string, number[]>();

// X-Forwarded-For пишет клиент: без своего прокси он подменяется в каждом
// запросе, и лимит обходится. Поэтому как в backend/ratelimit.py: читаем XFF
// только при PINLY_TRUST_PROXY=1 (строгое сравнение: "0"/"false" доверие не
// включают), и берём последнее значение — его добавляет наш прокси.
function bucket(req: NextRequest): { key: string; limit: number } {
  if (process.env.PINLY_TRUST_PROXY === "1") {
    const last = req.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
    if (last) return { key: last, limit: MAX_PER_WINDOW };
  }
  return { key: SHARED_KEY, limit: MAX_PER_WINDOW_SHARED };
}

function tooFrequent(key: string, limit: number): boolean {
  const now = Date.now();
  const recent = (hits.get(key) ?? []).filter((t) => now - t < WINDOW_MS);
  if (recent.length >= limit) {
    hits.set(key, recent);
    return true;
  }
  recent.push(now);
  hits.set(key, recent);
  // корзины не должны расти бесконечно
  if (hits.size > 10_000) {
    for (const [k, v] of hits) if (now - (v[v.length - 1] ?? 0) >= WINDOW_MS) hits.delete(k);
  }
  return false;
}

function reply(
  req: NextRequest,
  body: unknown,
  status: number,
  extra?: Record<string, string>,
): NextResponse {
  return NextResponse.json(body, {
    status,
    headers: { ...corsHeaders(req.headers.get("origin")), ...extra },
  });
}

// Префлайт: браузер спрашивает разрешение до POST с multipart (веб-версия
// Expo, отладчик). Нативному приложению префлайт не нужен.
export function OPTIONS(req: NextRequest) {
  return new NextResponse(null, {
    status: 204,
    headers: corsHeaders(req.headers.get("origin")),
  });
}

// Читаем тело потоком с жёстким потолком: Content-Length может отсутствовать
// или врать, поэтому одного заголовка мало. Возвращаем null при превышении —
// остаток тела не буферизуем, поток отменяем.
async function readLimitedBody(req: NextRequest, limit: number): Promise<ArrayBuffer | null> {
  const body = req.body;
  if (!body) return new ArrayBuffer(0);
  const reader = body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel().catch(() => undefined);
      return null;
    }
    chunks.push(value);
  }
  const out = new Uint8Array(new ArrayBuffer(size));
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out.buffer;
}

export async function POST(req: NextRequest) {
  const { key, limit: maxPerWindow } = bucket(req);
  if (tooFrequent(key, maxPerWindow)) {
    return reply(
      req,
      { error: "Слишком много запросов подряд — попробуйте через минуту." },
      429,
      { "Retry-After": "60" },
    );
  }

  const contentLength = req.headers.get("content-length");
  if (contentLength !== null) {
    const declared = Number(contentLength);
    if (Number.isFinite(declared) && declared > MAX_BODY_BYTES) {
      return reply(req, { error: TOO_LARGE_TEXT }, 413);
    }
  }

  let bytes: ArrayBuffer | null;
  try {
    bytes = await readLimitedBody(req, MAX_BODY_BYTES);
  } catch {
    return reply(req, { error: NO_FILE_TEXT }, 400);
  }
  if (bytes === null) {
    return reply(req, { error: TOO_LARGE_TEXT }, 413);
  }

  let form: FormData;
  try {
    // Разбор уже ограниченного буфера: req.formData() прочитал бы тело целиком
    // без потолка. Content-Type с boundary передаём как есть.
    const contentType = req.headers.get("content-type") ?? "";
    form = await new Response(bytes, {
      headers: { "content-type": contentType },
    }).formData();
  } catch {
    return reply(req, { error: NO_FILE_TEXT }, 400);
  }

  const file = form.get("file");
  if (!(file instanceof File)) {
    return reply(req, { error: NO_FILE_TEXT }, 400);
  }
  if (file.size > MAX_PHOTO_BYTES) {
    return reply(req, { error: TOO_LARGE_TEXT }, 413);
  }

  const requested = Number(req.nextUrl.searchParams.get("limit") ?? 24);
  const limit = Math.min(Math.max(Number.isFinite(requested) ? requested : 24, 1), MAX_LIMIT);

  const result = await searchByPhoto(new Uint8Array(await file.arrayBuffer()), limit);

  switch (result.status) {
    case "ok": {
      // История поиска: для вошедшего пользователя запоминаем вектор фото
      // (сам файл не храним). Запись не блокирует ответ и не ломает поиск.
      const session =
        bearerFrom(req.headers.get("authorization")) ??
        req.cookies.get(SESSION_COOKIE)?.value ??
        null;
      if (session) {
        void backendJson("/api/search/history", {
          method: "POST",
          session,
          timeoutMs: 1200,
          body: { kind: "image", vector: result.vector },
        });
      }
      // caption отдаём наружу: он объясняет, что именно искали. Без него
      // пустая выдача выглядит как поломка, хотя модель просто не узнала
      // на фото ничего из ленты. Сам вектор запроса наружу не отдаём.
      return reply(
        req,
        {
          pins: result.pins,
          indexed: result.indexed,
          caption: result.caption,
        },
        200,
      );
    }
    case "no-key":
      return reply(
        req,
        {
          error: localEmbeddings()
            ? "Поиск по фото не настроен: нет весов локальной модели. Скачайте их: python -m backend.local_embed.weights"
            : "Поиск по фото не настроен: добавьте EMBED_API_KEY и CROWLLM_API_KEY в web/.env.local.",
        },
        503,
      );
    case "empty-index":
      return reply(
        req,
        {
          error:
            "Индекс пуст: прогрейте ленту (npm run warm), затем npm run index и npm run index -- --images.",
        },
        503,
      );
    case "bad-image":
      return reply(req, { error: "Это не читается как JPG, PNG или WebP." }, 400);
    case "too-large":
      return reply(req, { error: TOO_LARGE_TEXT }, 413);
    case "upstream-failed": {
      // Клиенту — общая фраза, провайдеру — ничего: message может содержать
      // кусок ответа провайдера. Диагностика остаётся в логах сервера.
      console.warn(`[search/image] ${result.message}`);
      return reply(req, { error: "Провайдер эмбеддингов не ответил." }, 502);
    }
  }
}
