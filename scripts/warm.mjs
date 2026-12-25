// Прогрев кэша: заполняет дисковый кэш ленты (Openverse) и картинок
// (/api/img), обращаясь к запущенному серверу через обычные роуты — ровно тот
// же путь кода, что у реальных пользователей.
//
// Использование: запустите сервер (npm start), затем `npm run warm`.
// Фоновый режим по расписанию: `npm run warm:loop` (или `--loop`),
// интервал WARM_INTERVAL_MIN минут (по умолчанию 20); в прод-запуске
// (`npm run start:all`) планировщик поднимается сам, если PINLY_WARM!=0.
// Троттлинг 4с между запросами ленты — чтобы не выйти за анонимный
// лимит Openverse 20 запросов/мин.

import { feedJobs, fetchFeedPage, imageUrl } from "./pins-source.mjs";

const BASE = process.env.WARM_BASE_URL ?? "http://localhost:3000";
const IMAGE_CONCURRENCY = 5;
const FEED_DELAY_MS = 4000;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function warmOnce() {
  console.log(`Прогрев кэша через ${BASE}…`);
  const imageUrls = new Set();
  let feeds = 0;
  let failures = 0;

  // План обхода общий с индексатором (pins-source): греется ровно то, что
  // потом индексируется.
  const jobs = feedJobs();

  for (const job of jobs) {
    try {
      const page = await fetchFeedPage(BASE, job);
      feeds++;
      for (const pin of page.pins) {
        if (pin.sourceUrl) imageUrls.add(pin.sourceUrl);
      }
      process.stdout.write(`\rлента: ${feeds}/${jobs.length} (пинов в кэше картинок: ${imageUrls.size})`);
    } catch (err) {
      failures++;
      console.error(`\nfail: ${JSON.stringify(job)} — ${err.message}`);
    }
    await sleep(FEED_DELAY_MS);
  }
  console.log("");

  // Картинки идут напрямую с flickr/wikimedia — лимитов Openverse нет,
  // греем параллельно.
  let done = 0;
  const queue = [...imageUrls];
  async function worker() {
    while (queue.length) {
      const u = queue.shift();
      try {
        const res = await fetch(imageUrl(BASE, u), {
          signal: AbortSignal.timeout(30000),
        });
        if (!res.ok) throw new Error(String(res.status));
        await res.arrayBuffer();
      } catch (err) {
        failures++;
        console.error(`img fail: ${u.slice(0, 90)} — ${err.message}`);
      }
      done++;
      process.stdout.write(`\rкартинки: ${done}/${imageUrls.size}`);
    }
  }
  await Promise.all(Array.from({ length: IMAGE_CONCURRENCY }, worker));
  console.log(`\nГотово: ${feeds} страниц ленты, ${done} картинок, ошибок: ${failures}.`);
}

const LOOP = process.argv.includes("--loop") || process.env.WARM_LOOP === "1";
const INTERVAL_MS = Math.max(1, Number(process.env.WARM_INTERVAL_MIN ?? 20)) * 60_000;
// В фоновом режиме даём серверу подняться, прежде чем стучаться в него.
const START_DELAY_MS = Number(process.env.WARM_START_DELAY_MS ?? (LOOP ? 15_000 : 0));

let stopping = false;
process.on("SIGINT", () => {
  stopping = true;
  process.exit(0);
});
process.on("SIGTERM", () => {
  stopping = true;
  process.exit(0);
});

async function run() {
  if (START_DELAY_MS > 0) await sleep(START_DELAY_MS);
  for (;;) {
    try {
      await warmOnce();
    } catch (e) {
      console.error("warm failed:", e.message);
      if (!LOOP) process.exit(1);
    }
    if (!LOOP || stopping) break;
    console.log(`Следующий прогрев через ${Math.round(INTERVAL_MS / 60_000)} мин…`);
    await sleep(INTERVAL_MS);
  }
}

run().catch((e) => {
  console.error("warm failed:", e.message);
  process.exit(1);
});
