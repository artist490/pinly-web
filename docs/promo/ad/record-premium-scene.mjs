// Съёмка премиальной сцены: макет телефона с живым интерфейсом,
// текстовая полоса слева, финальная карточка.
//
//   node docs/promo/ad/record-premium-scene.mjs --format=master --seconds=32

import { chromium } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const args = Object.fromEntries(
  process.argv.slice(2).map((a) => {
    const [k, v = 'true'] = a.replace(/^--/, '').split('=');
    return [k, v];
  }),
);
const FORMAT = args.format || 'master';
const SIZES = {
  master: [1920, 1080],
  vertical: [1080, 1920],
  square: [1080, 1080],
};
const [W, H] = SIZES[FORMAT] || SIZES.master;
const SECONDS = Number(args.seconds || 31);
const OUT_DIR = path.join(os.tmpdir(), `pinly-premium-${FORMAT}`);
fs.rmSync(OUT_DIR, { recursive: true, force: true });
fs.mkdirSync(OUT_DIR, { recursive: true });

// Путь с кириллицей кодировать нужно один раз, иначе получится %25D0...
const PAGE = pathToFileURL(path.resolve(process.cwd(), 'docs/promo/ad/premium-scene.html')).href;

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: W, height: H },
  deviceScaleFactor: 1,
  recordVideo: { dir: OUT_DIR, size: { width: W, height: H } },
  locale: 'ru-RU',
});
const page = await context.newPage();
await page.goto(PAGE, { waitUntil: 'load' });
// Формат задаётся атрибутом на <body> — проставляем после загрузки стилей.
await page.evaluate((fmt) => { document.body.dataset.format = fmt; }, FORMAT);

// Ждём, пока видео внутри телефона реально пошло.
await page.waitForFunction(
  () => {
    const v = document.querySelector('video');
    return v && v.readyState >= 2 && !v.paused;
  },
  null,
  { timeout: 15000 },
);
await page.waitForTimeout(SECONDS * 1000);

await context.close();
await browser.close();

const videos = fs.readdirSync(OUT_DIR).filter((f) => f.endsWith('.webm'));
if (!videos.length) {
  console.error('видео не записано');
  process.exit(1);
}
const target = path.join(OUT_DIR, `pinly-premium-${FORMAT}.webm`);
fs.renameSync(path.join(OUT_DIR, videos[0]), target);
console.log('готово:', target);
