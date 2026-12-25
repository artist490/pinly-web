// Прокси картинок источников: скачивает оригинал с сервера (flickr,
// wikimedia и др. доступны напрямую) и стримит с дисковым кэшем.
//
// Публичный эндпоинт, поэтому ограничители: список хостов, проверка,
// что апстрим действительно отдаёт картинку, потолок размера, квота
// дискового кэша и бюджет новых скачиваний. Ограничения по IP здесь
// сознательно нет: у route-хендлера нет адреса клиента, а доверять
// X-Forwarded-For без своего прокси — значит ограничивать себя. Дорого
// стоит один раз на URL: дальше отвечает дисковый кэш, а новые скачивания
// ограничены общим бюджетом (попадания в кэш его не тратят).

import { mkdir, readFile, stat, unlink, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { NextRequest, NextResponse } from "next/server";
import sharp from "sharp";
import { MAX_IMG_BYTES, imageHash, isAllowedImgHost, sniffImageType } from "@/lib/server/img-proxy";
import { corsHeaders } from "@/lib/server/cors";

const CACHE_DIR = join(process.cwd(), ".cache", "img");
// 5 с на скачивание оригинала: медленный источник не должен держать карточку
// ленты двадцать секунд — при таймауте картинка просто не покажется.
const TIMEOUT_MS = 5000;
const SWEEP_TTL_MS = 30 * 24 * 60 * 60 * 1000;
// Квота кэша: при переполнении sweep удаляет самые старые файлы (по mtime).
const MAX_CACHE_BYTES = 256 * 1024 * 1024;
const MAX_CACHE_FILES = 5000;
const SWEEP_EVERY_WRITES = 50;
const SWEEP_EVERY_BYTES = 32 * 1024 * 1024;
// Бюджет новых скачиваний в минуту без привязки к IP: попадания в кэш и
// дедуплицированные запросы его не расходуют. Один клиент теоретически может
// исчерпать бюджет новинок, но уже закэшированные картинки продолжат отдаваться;
// для честного per-IP лимита нужен прокси перед приложением.
const DOWNLOAD_WINDOW_MS = 60_000;
const MAX_NEW_DOWNLOADS_PER_WINDOW = 60;
const HEADERS = {
  "Cache-Control": "public, max-age=31536000, immutable",
  "X-Content-Type-Options": "nosniff",
} as const;

let writesSinceSweep = 0;
let bytesSinceSweep = 0;
let sweeping = false;
const downloads = new Map<string, Promise<Buffer>>();
const downloadTimes: number[] = [];
// ?w=… — ресайз на лету: оригинал всё равно качается один раз и лежит в .bin,
// а уменьшенный WebP кешируется рядом (<md5>-w<ширина>.webp). Карточка ленты
// и мобильный клиент получают десятки КБ вместо многомегабайтного оригинала.
const RESIZE_MIN_W = 48;
const RESIZE_MAX_W = 1920;
const resizePending = new Map<string, Promise<Buffer>>();

class UpstreamError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

class DownloadBudgetError extends Error {}

function takeDownloadBudget(): boolean {
  const now = Date.now();
  while (downloadTimes.length > 0 && now - downloadTimes[0] >= DOWNLOAD_WINDOW_MS) {
    downloadTimes.shift();
  }
  if (downloadTimes.length >= MAX_NEW_DOWNLOADS_PER_WINDOW) return false;
  downloadTimes.push(now);
  return true;
}

async function download(url: string): Promise<Buffer> {
  // redirect: "manual" — редирект мог бы увести на неразрешённый хост.
  // User-Agent: Wikimedia и часть CDN отдают 403 анонимному Node-запросу.
  const res = await fetch(url, {
    signal: AbortSignal.timeout(TIMEOUT_MS),
    redirect: "manual",
    headers: { "User-Agent": "Pinly/1.0 (local demo)" },
  });
  if (res.status >= 300 && res.status < 400) throw new UpstreamError(502, "upstream redirect");
  if (!res.ok) throw new UpstreamError(502, `upstream ${res.status}`);
  const type = (res.headers.get("content-type") ?? "").split(";")[0].trim();
  if (!type.startsWith("image/")) throw new UpstreamError(502, "upstream is not an image");
  if (!res.body) throw new UpstreamError(502, "empty upstream body");

  const reader = res.body.getReader();
  const chunks: Buffer[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > MAX_IMG_BYTES) {
      await reader.cancel();
      throw new UpstreamError(502, "image too large");
    }
    chunks.push(Buffer.from(value));
  }
  return Buffer.concat(chunks);
}

// Картинки источника не удаляются из Openverse, поэтому кэш может расти
// бесконечно: раз в несколько записей (или раз в 32 МБ) убираем то, чем не
// пользовались месяц, и подрезаем самые старые файлы до квоты.
async function sweepImages(): Promise<void> {
  const cutoff = Date.now() - SWEEP_TTL_MS;
  const { readdir } = await import("node:fs/promises");
  const names = await readdir(CACHE_DIR).catch(() => [] as string[]);
  const kept: { path: string; mtimeMs: number; size: number }[] = [];
  let total = 0;
  for (const name of names) {
    if (!name.endsWith(".bin") && !name.endsWith(".webp")) continue;
    const path = join(CACHE_DIR, name);
    const info = await stat(path).catch(() => null);
    if (!info) continue;
    if (info.mtimeMs < cutoff) {
      await unlink(path).catch(() => undefined);
      continue;
    }
    kept.push({ path, mtimeMs: info.mtimeMs, size: info.size });
    total += info.size;
  }
  if (total <= MAX_CACHE_BYTES && kept.length <= MAX_CACHE_FILES) return;
  kept.sort((a, b) => a.mtimeMs - b.mtimeMs);
  let index = 0;
  while (index < kept.length && (total > MAX_CACHE_BYTES || kept.length - index > MAX_CACHE_FILES)) {
    await unlink(kept[index].path).catch(() => undefined);
    total -= kept[index].size;
    index++;
  }
}

function scheduleSweep(): void {
  if (sweeping) return;
  sweeping = true;
  sweepImages()
    .catch(() => undefined)
    .finally(() => {
      sweeping = false;
    });
}

async function cachedImage(url: string): Promise<{ data: Buffer; digest: string }> {
  const digest = imageHash(url);
  const file = join(CACHE_DIR, `${digest}.bin`);
  const hit = await readFile(file).catch(() => null);
  if (hit) return { data: hit, digest };

  // Одновременные запросы одного URL ждут одну загрузку, а не качают заново.
  const pending = downloads.get(digest);
  if (pending) return { data: await pending, digest };

  if (!takeDownloadBudget()) throw new DownloadBudgetError("download budget exhausted");

  const job = (async () => {
    const data = await download(url);
    try {
      await mkdir(CACHE_DIR, { recursive: true });
      await writeFile(file, data);
      writesSinceSweep++;
      bytesSinceSweep += data.length;
      if (writesSinceSweep >= SWEEP_EVERY_WRITES || bytesSinceSweep >= SWEEP_EVERY_BYTES) {
        writesSinceSweep = 0;
        bytesSinceSweep = 0;
        scheduleSweep();
      }
    } catch {
      // кэш недоступен — просто отдаём
    }
    return data;
  })();
  downloads.set(digest, job);
  try {
    return { data: await job, digest };
  } finally {
    if (downloads.get(digest) === job) downloads.delete(digest);
  }
}

async function resizedWebp(url: string, width: number): Promise<Buffer> {
  const digest = imageHash(url);
  const file = join(CACHE_DIR, `${digest}-w${width}.webp`);
  const hit = await readFile(file).catch(() => null);
  if (hit) return hit;
  const key = `${digest}-w${width}`;
  const pending = resizePending.get(key);
  if (pending) return pending;
  const job = (async () => {
    const { data } = await cachedImage(url);
    const out = await sharp(data, { failOn: "none" })
      .rotate()
      .resize({ width, withoutEnlargement: true })
      .webp({ quality: 78 })
      .toBuffer();
    try {
      await mkdir(CACHE_DIR, { recursive: true });
      await writeFile(file, out);
      writesSinceSweep++;
      bytesSinceSweep += out.length;
      if (writesSinceSweep >= SWEEP_EVERY_WRITES || bytesSinceSweep >= SWEEP_EVERY_BYTES) {
        writesSinceSweep = 0;
        bytesSinceSweep = 0;
        scheduleSweep();
      }
    } catch {
      // кэш недоступен — отдаём из памяти
    }
    return out;
  })();
  resizePending.set(key, job);
  try {
    return await job;
  } finally {
    if (resizePending.get(key) === job) resizePending.delete(key);
  }
}

export async function GET(req: NextRequest) {
  const cors = corsHeaders(req.headers.get("origin"));
  const url = req.nextUrl.searchParams.get("u");
  if (!url || !/^https:\/\//.test(url)) {
    return NextResponse.json({ error: "bad url" }, { status: 400, headers: cors });
  }
  let host: string;
  try {
    host = new URL(url).host;
  } catch {
    return NextResponse.json({ error: "bad url" }, { status: 400, headers: cors });
  }
  if (!isAllowedImgHost(host)) {
    return NextResponse.json({ error: "host not allowed" }, { status: 403, headers: cors });
  }

  const wRaw = req.nextUrl.searchParams.get("w");
  const wNum = wRaw ? Number.parseInt(wRaw, 10) : 0;
  const width =
    Number.isFinite(wNum) && wNum > 0
      ? Math.min(RESIZE_MAX_W, Math.max(RESIZE_MIN_W, wNum))
      : 0;

  let image: { data: Buffer; contentType: string };
  try {
    if (width > 0) {
      try {
        image = { data: await resizedWebp(url, width), contentType: "image/webp" };
      } catch (err) {
        if (err instanceof DownloadBudgetError || err instanceof UpstreamError) throw err;
        // sharp не смог перекодировать — отдаём оригинал, а не ошибку
        const original = await cachedImage(url);
        image = { data: original.data, contentType: sniffImageType(original.data) ?? "image/jpeg" };
      }
    } else {
      const original = await cachedImage(url);
      // Тип по сигнатуре байтов: кэш хранит .bin без заголовков апстрима,
      // а врать про image/jpeg для PNG — путь к странным решениям браузера.
      image = { data: original.data, contentType: sniffImageType(original.data) ?? "image/jpeg" };
    }
  } catch (err) {
    if (err instanceof DownloadBudgetError) {
      return NextResponse.json(
        { error: "too many new downloads" },
        { status: 429, headers: { ...cors, "Retry-After": "60" } },
      );
    }
    if (err instanceof UpstreamError) {
      // детали апстрима пишет access_log, наружу — только класс отказа:
      // по сообщению нельзя перебирать allowlist хостов
      return NextResponse.json({ error: "upstream refused" }, { status: err.status, headers: cors });
    }
    return NextResponse.json({ error: "fetch failed" }, { status: 504, headers: cors });
  }

  return new NextResponse(new Uint8Array(image.data), {
    // CORS — для веб-версии Expo и отладчика: картинки грузятся кросс-доменно
    // с origin Metro. Сессии этот роут не требует, поэтому credentials не
    // выдаём (см. src/lib/server/cors.ts).
    headers: { "Content-Type": image.contentType, ...HEADERS, ...cors },
  });
}
