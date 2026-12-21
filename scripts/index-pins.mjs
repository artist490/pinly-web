// Индексация пинов для векторного поиска.
//
// Собирает пины лентами через запущенный сайт (GET /api/feed — тот же план
// страниц, что у npm run warm, поэтому ответы берутся из прогретого кэша),
// считает эмбеддинги cohere/embed-5-fast через routerai.ru и пишет
// web/.cache/vectors.json.
//
//   npm run index              — текстовые векторы (умный поиск по слову)
//   npm run index -- --images  — векторы картинок (поиск по фото)
//
// Модель мультимодальная: текст и картинка лежат в одном пространстве, поэтому
// запрос-фото находит и текстовые векторы. Отдельный проход по картинкам нужен,
// чтобы «найди похожее» сравнивало фотографию с фотографией: стиль и композиция
// в тексте описаны плохо.
//
// Формат записи — version 4 (центрирование): векторы разных моделей (и
// размерностей) для косинуса несовместимы, поэтому хранилище помнит model и
// dim, а сайт при несовпадении считает индекс пустым.
//
// Нужен запущенный сайт (npm start) — он же прокси картинок /api/img; без него
// --images качать оригиналы негде.
// Требуется EMBED_API_KEY в web/.env.local (скрипт читает файл сам).
// Повторные запуски бесплатны: уже проиндексированные пины пропускаются.

import { mkdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { STORE_PATH, embedClient, siteBase } from "./embed-client.mjs";
import { collectFeedPins, pinDataUrl, pinText } from "./pins-source.mjs";

// 4 — центрирование (см. src/lib/server/vector-store.ts): после наполнения из
// векторов вычитается средний по виду, и средние пишутся в файл.
const STORE_VERSION = 4;
const BATCH = 32;

/** Вычесть средний вектор и отнормировать. */
function centerVector(vector, mean) {
  const shifted = vector.map((v, i) => v - mean[i]);
  const norm = Math.sqrt(shifted.reduce((s, v) => s + v * v, 0));
  return norm ? shifted.map((v) => v / norm) : shifted;
}

/** Новый вектор в уже центрированном индексе центрируем тем же средним:
 *  сырой вектор иначе живёт в другом пространстве, чем запрос. */
function centeredFor(store, kind, vector) {
  const mean = store.means?.[kind];
  return mean?.length === vector.length ? centerVector(vector, mean) : vector;
}

/** Центрирование индекса: вычесть средний вектор по виду, отнормировать.
 *  Виды, у которых среднее уже посчитано, пропускаем: их векторы (старые и
 *  новые, центрированные в centeredFor) уже в нужном пространстве, а
 *  повторное вычитание испортило бы индекс. */
function addCentering(store) {
  store.means = store.means ?? {};
  for (const kind of ["text", "image"]) {
    if (store.means[kind]?.length) continue;
    const rows = store.items.filter((it) => it.kind === kind && it.vector?.length);
    // меньше двух векторов — среднее вырождено (сам вектор), не центрируем
    if (rows.length < 2) continue;
    const dim = rows[0].vector.length;
    const mean = new Array(dim).fill(0);
    for (const it of rows) for (let i = 0; i < dim; i++) mean[i] += it.vector[i] / rows.length;
    store.means[kind] = mean;
    for (const it of rows) it.vector = centerVector(it.vector, mean);
  }
  return store.means;
}

const IMAGE_MODE = process.argv.includes("--images");
// --both: текст и картинки за один обход ленты (обход — самая долгая часть).
const BOTH_MODE = process.argv.includes("--both");
// Эндпоинт картинок бэкенда ограничен 120 запросами в минуту: без паузы
// быстрый проход по индексу начинал получать 429 и молча пропускал пины.
const IMAGE_PACE_MS = 500;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function readStore(config) {
  try {
    const parsed = JSON.parse(await readFile(STORE_PATH, "utf8"));
    const compatible =
      parsed.version === STORE_VERSION &&
      parsed.model === config.model &&
      parsed.dim === config.dimensions;
    if (compatible) return parsed;
    console.log(
      `хранилище другой модели/размерности (v${parsed.version} ${parsed.model} dim ${parsed.dim}) — переиндексация с нуля`,
    );
  } catch {
    // нового хранилища ещё нет
  }
  return { version: STORE_VERSION, model: config.model, dim: config.dimensions, means: {}, items: [] };
}

// Вектор округляется до 4 знаков: файл втрое меньше, косинус меняется
// в 6-м знаке - ниже шума int8. Средние (means) идут как есть: они делятся
// между процессами, точность важнее размера.
function compactStore(store) {
  return JSON.stringify({
    ...store,
    items: store.items.map((it) => ({
      ...it,
      vector: it.vector.map((v) => Math.round(v * 10000) / 10000),
    })),
  });
}

async function persist(store) {
  await mkdir(dirname(STORE_PATH), { recursive: true });
  // Атомарная замена, как в backend/embeddings.py: Python читает этот же файл
  // и не должен увидеть полузаписанный JSON, пока идёт сохранение.
  const tmp = `${STORE_PATH}.${process.pid}.tmp`;
  try {
    await writeFile(tmp, compactStore(store), "utf8");
    await rename(tmp, STORE_PATH);
  } finally {
    await unlink(tmp).catch(() => {});
  }
}

// Ключ — вид + пин: один и тот же пин может стоять в индексе и текстом, и
// картинкой, и эти векторы не должны перезаписывать друг друга.
const key = (kind, id) => `${kind}:${id}`;
const indexItems = (store) => new Map(store.items.map((it) => [key(it.kind, it.pin.id), it]));

async function indexText(client, pins, store) {
  const byKey = indexItems(store);
  const todo = pins.filter((p) => !byKey.has(key("text", p.id)));
  console.log(`новых текстов: ${todo.length} (векторов в хранилище: ${store.items.length})`);

  for (let i = 0; i < todo.length; i += BATCH) {
    const batch = todo.slice(i, i + BATCH);
    const vectors = await client.texts(batch.map(pinText));
    batch.forEach((pin, j) =>
      byKey.set(key("text", pin.id), {
        pin,
        vector: centeredFor(store, "text", vectors[j]),
        kind: "text",
      }),
    );
    store.items = [...byKey.values()];
    // персист после каждого батча — прерывание не теряет прогресс
    await persist(store);
    process.stdout.write(`\rтекст: ${Math.min(i + BATCH, todo.length)}/${todo.length}`);
  }
  console.log("");
}

async function indexImages(client, pins, store) {
  const byKey = indexItems(store);
  const todo = pins.filter((p) => !byKey.has(key("image", p.id)));
  console.log(`новых картинок: ${todo.length} (векторов в хранилище: ${store.items.length})`);

  let done = 0;
  let failed = 0;
  for (const pin of todo) {
    try {
      const raw = await client.image(await pinDataUrl(siteBase(), pin));
      const vector = centeredFor(store, "image", raw);
      byKey.set(key("image", pin.id), { pin, vector, kind: "image" });
      store.items = [...byKey.values()];
      await persist(store);
    } catch (err) {
      failed++;
      console.log(`\nпропущен ${pin.id}: ${err.message}`);
    }
    await sleep(IMAGE_PACE_MS);
    process.stdout.write(`\rкартинки: ${++done}/${todo.length} (ошибок: ${failed})`);
  }
  console.log("");
}

async function main() {
  const client = await embedClient();
  if (client.config.backend === "api" && !client.config.key) {
    console.error("Нет EMBED_API_KEY. Добавьте ключ routerai.ru в web/.env.local.");
    process.exit(1);
  }
  if (client.config.backend === "local") {
    console.log(
      `векторы: локальный ruCLIP (${client.config.model}) через ${client.config.baseUrl}\n` +
        "нужен запущенный API: npm run dev:all (FastAPI на :8000)",
    );
  }
  const base = siteBase();
  console.log(`сайт: ${base}\nmodel: ${client.config.model}, dim: ${client.config.dimensions}`);

  const pins = await collectFeedPins(base, (done, total, count) =>
    process.stdout.write(`\rлента: ${done}/${total} (пинов: ${count})`),
  );
  console.log(`\nПинов с оригиналами: ${pins.length}`);
  if (pins.length === 0) {
    console.log("Нужен запущенный сайт: npm start (и прогрев ленты — npm run warm)");
    process.exitCode = 1;
    return;
  }

  const store = await readStore(client.config);
  if (BOTH_MODE) {
    await indexText(client, pins, store);
    await indexImages(client, pins, store);
  } else if (IMAGE_MODE) await indexImages(client, pins, store);
  else await indexText(client, pins, store);

  // Центрирование — последним шагом и только по готовому индексу: среднее
  // векторов, посчитанное на половине пинов, сдвигало бы всю выдачу.
  addCentering(store);
  await persist(store);

  const kinds = new Map();
  for (const item of store.items) kinds.set(item.kind, (kinds.get(item.kind) ?? 0) + 1);
  console.log(
    `Готово: ${store.items.length} векторов (${[...kinds].map(([k, n]) => `${k}: ${n}`).join(", ")}) в ${STORE_PATH}`,
  );
}

main().catch((e) => {
  console.error("index failed:", e.message);
  process.exit(1);
});
