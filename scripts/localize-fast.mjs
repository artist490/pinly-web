// Мгновенная локальная база картинок БЕЗ сети.
//
// В .cache/img/*.bin лежит прокси-кэш /api/img (байты настоящих внешних
// картинок, фетчнутых ранее прогревателем/индексатором). Копируем валидные
// (jpeg/png, >2 КБ) в .data/uploads под валидными upload-именами
// (<32lowerhex>.ext, имя детерминировано от хеша содержимого — одинаковые
// байты дают одинаковое имя => дедуп), и пишем идемпотентный манифест
// .cache/localized-manifest.json (key=file -> upId/title/category/...).
//
//   node scripts/localize-fast.mjs
//
// За секунды даёт сотни локальных картинок. Повторный запуск — no-op по
// файлам и upId (детерминизм), INSERT OR IGNORE в БД не дублирует.

import { mkdir, readFile, writeFile, readdir, stat } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join } from "node:path";

const ROOT = process.cwd();
const UPLOADS_DIR = join(ROOT, ".data", "uploads");
const CACHE_IMG = join(ROOT, ".cache", "img");
const MANIFEST_PATH = join(ROOT, ".cache", "localized-manifest.json");
const ALLOWED_EXT = new Set(["jpg", "jpeg", "png", "webp"]);

const kind = (buf) => {
  const h = buf.slice(0, 12);
  if (h.slice(0, 2).equals(Buffer.from([0xff, 0xd8]))) return "jpg";
  if (h.slice(0, 4).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47]))) return "png";
  if (h.slice(0, 4).equals(Buffer.from("RIFF")) && h.slice(8, 12).equals(Buffer.from("WEBP"))) return "webp";
  return "";
};
const validKind = (buf) => {
  const k = kind(buf);
  return k && buf.length > 2000 ? k : null;
};
const nameFrom = (hashHex, ext) => `${hashHex.slice(0, 32)}.${ext}`;
const upIdFrom = (name) => `up-${createHash("sha256").update(name).digest("hex").slice(0, 32)}`;

const exists = async (p) => {
  try {
    return (await stat(p)).isFile();
  } catch {
    return false;
  }
};

async function loadManifest() {
  try {
    return JSON.parse(await readFile(MANIFEST_PATH, "utf8"));
  } catch {
    return {};
  }
}
const saveManifest = async (m) => {
  await mkdir(join(ROOT, ".cache"), { recursive: true });
  await writeFile(MANIFEST_PATH, JSON.stringify(m, null, 0), "utf8");
};

async function main() {
  const fs = await import("node:fs/promises");
  const m = await loadManifest();

  let onDiskValid = 0, copied = 0, already = 0, invalid = 0, cacheValid = 0;

  // 1) уже лежащие в uploads валидные картинки -> манифест (без пересылки)
  for (const f of await readdir(UPLOADS_DIR)) {
    const p = join(UPLOADS_DIR, f);
    if (!(await exists(p))) continue;
    const ext = f.split(".").pop().toLowerCase();
    if (!ALLOWED_EXT.has(ext)) continue;
    const buf = await readFile(p);
    if (!validKind(buf)) continue;
    onDiskValid++;
    if (!m[f]) m[f] = { file: f, upId: upIdFrom(f), title: "Локальная картинка", category: "Микс", tags: "[]", author: "Pinly Контент", width: 800, height: 1200, bytes: buf.length, source: "uploads" };
  }

  // 2) .cache/img/*.bin -> uploads (копия только отсутствующих)
  for (const f of await readdir(CACHE_IMG)) {
    const p = join(CACHE_IMG, f);
    const buf = await readFile(p).catch(() => null);
    if (!buf) continue;
    const k = validKind(buf);
    if (!k) { invalid++; continue; }
    cacheValid++;
    const hash = createHash("sha256").update(buf).digest("hex");
    const name = nameFrom(hash, k);
    const dest = join(UPLOADS_DIR, name);
    if (await exists(dest)) {
      already++;
    } else {
      await writeFile(dest, buf);
      copied++;
    }
    if (!m[name]) m[name] = { file: name, upId: upIdFrom(name), title: `Локальная картинка ${name.slice(0, 8)}`, category: "Микс", tags: "[]", author: "Pinly Контент", width: 800, height: 1200, bytes: buf.length, source: "cache" };
  }

  await saveManifest(m);
  console.log(`uploads валидных на диске: ${onDiskValid}`);
  console.log(`кэш .bin валидных: ${cacheValid}, скопировано новых: ${copied}, уже было: ${already}, битых: ${invalid}`);
  console.log(`всего файлов картинок в uploads: ${await readdir(UPLOADS_DIR).then((a) => a.length)}`);
  console.log(`записей в манифесте: ${Object.keys(m).length} -> ${MANIFEST_PATH}`);
}

main().catch((e) => {
  console.error("fast failed:", e.message);
  process.exit(1);
});