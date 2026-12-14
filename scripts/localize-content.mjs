// Локальная база картинок: скачивает картинки внешних пинов ленты в
// .data/uploads под валидными upload-именами и пишет манифест
// .cache/localized-manifest.json (key=sourceUrl -> {upId,file,title,...}).
//
//   node scripts/localize-content.mjs          — скачать недостающее
//
// Идемпотентно: имя файла и upId детерминированы от хеша содержимого байтов
// (одинаковые байты -> одинаковый файл и upId -> повторные запуски и разные
// индексаторы не плодят дубли), а уже скачанные sourceUrl пропускаются по
// ключу манифеста. INSERT OR IGNORE в БД не дублирует пины.
//
// Картинки идут через сайт-прокси GET ${base}/api/img?u=... (тот же allowlist
// хостов и дисковый кэш .cache/img, что у ленты) — наружу только разрешённые
// хосты. Параллельно 6 воркеров, но не давим хостинг (50 мс между задачами).

import { mkdir, readFile, writeFile, stat } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { collectFeedPins, imageUrl } from "./pins-source.mjs";
import { siteBase } from "./embed-client.mjs";

const UPLOADS_DIR = join(process.cwd(), ".data", "uploads");
const MANIFEST_PATH = join(process.cwd(), ".cache", "localized-manifest.json");
const MAX_BYTES = 10 * 1024 * 1024;
const ALLOWED_EXT = new Set(["jpg", "jpeg", "png", "webp", "mp4", "webm"]);
const CONCURRENCY = 6;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const normUrl = (u) => String(u || "").trim();

const extFrom = (ct, url) => {
  const ctExt = (ct || "").split(";")[0].trim().toLowerCase().replace(/^image\//, "").replace("jpeg", "jpg");
  if (ctExt && ALLOWED_EXT.has(ctExt)) return ctExt;
  const m = (url || "").split("?")[0].match(/\.([a-z0-9]+)$/i);
  return ALLOWED_EXT.has(m ? m[1].toLowerCase() : "") ? m[1].toLowerCase() : "jpg";
};

// Детерминированные имя/upId из хеша содержимого -> никаких дублей при повторах.
const nameFromContent = (buf, ext) => `${createHash("sha256").update(buf).digest("hex").slice(0, 32)}.${ext}`;
const upIdFrom = (name) => `up-${createHash("sha256").update(name).digest("hex").slice(0, 32)}`;
const isFile = async (p) => {
  try {
    return (await stat(p)).isFile();
  } catch {
    return false;
  }
};

let manifest = {};
const pendSaveQueue = [];
let saving = false;

async function loadManifest() {
  try {
    return JSON.parse(await readFile(MANIFEST_PATH, "utf8"));
  } catch {
    return {};
  }
}
async function saveManifest() {
  await mkdir(join(process.cwd(), ".cache"), { recursive: true });
  await writeFile(MANIFEST_PATH, JSON.stringify(manifest, null, 0), "utf8");
}
async function pendSave() {
  pendSaveQueue.push(1);
  if (saving) return;
  saving = true;
  try {
    while (pendSaveQueue.length) {
      pendSaveQueue.length = 0;
      await saveManifest();
      await sleep(1500);
    }
  } finally {
    saving = false;
  }
}

async function fetchBytes(base, pin) {
  const url = imageUrl(base, pin.sourceUrl); // /api/img?u=... через прокси
  const res = await fetch(url, { signal: AbortSignal.timeout(60000) });
  if (!res.ok) throw new Error(`прокси ${res.status}`);
  return { buf: Buffer.from(await res.arrayBuffer()), ct: res.headers.get("content-type") || "" };
}

async function handle(base, pin) {
  const key = normUrl(pin.sourceUrl);
  try {
    const { buf, ct } = await fetchBytes(base, pin);
    if (buf.length === 0) throw new Error("пустой файл");
    if (buf.length > MAX_BYTES) {
      manifest[key] = { skippedLarge: true, id: pin.id, title: pin.title };
      return "skip";
    }
    const ext = extFrom(ct, pin.sourceUrl);
    const name = nameFromContent(buf, ext);
    const dest = join(UPLOADS_DIR, name);
    if (!(await isFile(dest))) await writeFile(dest, buf);
    manifest[key] = {
      upId: upIdFrom(name),
      file: name,
      title: (pin.title || "").trim() || "Локальная картинка",
      description: pin.description || "",
      category: pin.category || "Микс",
      tags: JSON.stringify(Array.isArray(pin.tags) ? pin.tags.slice(0, 8) : []),
      author: pin.author || "Pinly Контент",
      width: pin.width || 800,
      height: pin.height || 1200,
      bytes: buf.length,
    };
    return "ok";
  } catch (err) {
    manifest[key] = { failed: true, id: pin.id, title: pin.title };
    return "fail";
  }
}

async function main() {
  const base = siteBase();
  console.log(`сайт: ${base}`);
  manifest = await loadManifest();
  console.log(`манифест: ${Object.keys(manifest).length} записей`);

  const pins = await collectFeedPins(base, (done, total, count) =>
    process.stdout.write(`\rлента: ${done}/${total} (пинов: ${count})`)
  );
  console.log(`\nпинов с оригиналами: ${pins.length}`);

  const external = pins.filter((p) => p.sourceUrl && !p.sourceUrl.startsWith("/"));
  console.log(`внешних: ${external.length}`);

  const todo = external.filter((p) => !manifest[normUrl(p.sourceUrl)]);
  console.log(`осталось скачать: ${todo.length}`);
  if (!todo.length) {
    console.log("нечего делать — все источники уже в манифесте");
    return;
  }

  let done = 0, failed = 0, skipped = 0;
  const start = Date.now();
  let nextIdx = 0;
  const worker = async () => {
    while (nextIdx < todo.length) {
      const pin = todo[nextIdx++];
      const r = await handle(base, pin);
      if (r === "ok") done++;
      else if (r === "fail") failed++;
      else skipped++;
      process.stdout.write(`\rкартинки: ok ${done} / fail ${failed} / skip ${skipped} (${todo.length})`);
      pendSave();
      await sleep(50);
    }
  };
  await Promise.all(Array.from({ length: CONCURRENCY }, worker));
  await saveManifest();
  console.log(`\nготово за ${((Date.now() - start) / 1000).toFixed(0)} с: ok ${done}, fail ${failed}, skip ${skipped}`);
  console.log(`записей в манифесте: ${Object.keys(manifest).length} -> ${MANIFEST_PATH}`);
}

main().catch((e) => {
  console.error("localize failed:", e.message);
  process.exit(1);
});