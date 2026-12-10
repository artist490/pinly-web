// Мобильная запись интерфейса Pinly: один связный «take» под рекламный ролик.
// Снимается с прод-сборки (localhost:3100), поэтому в кадре нет служебных
// элементов dev-сервера.
//
// Сценарий: лента → пин → сохранение в один клик → выбор доски →
// «Ваши доски» → доска «Ремонт в спальне».

import { chromium } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const args = Object.fromEntries(
  process.argv.slice(2).map((a) => {
    const [k, v = 'true'] = a.replace(/^--/, '').split('=');
    return [k, v];
  }),
);
const BASE = args.base || 'http://localhost:3100';
const OUT_DIR = path.join(os.tmpdir(), 'pinly-ui-phone');
fs.rmSync(OUT_DIR, { recursive: true, force: true });
fs.mkdirSync(OUT_DIR, { recursive: true });

const COOKIE_FILE = path.join(os.tmpdir(), 'pinly-cookie.txt');
if (!fs.existsSync(COOKIE_FILE)) {
  console.error('нет файла с сессией:', COOKIE_FILE);
  process.exit(1);
}
const [cookieName, cookieValue] = fs.readFileSync(COOKIE_FILE, 'utf8').trim().split('=');

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  isMobile: true,
  hasTouch: true,
  locale: 'ru-RU',
  // Размер не задаём: Playwright пишет кадр в масштабе deviceScaleFactor,
  // иначе картинка остаётся в углу, а остаток кадра — серой полосой.
  recordVideo: { dir: OUT_DIR },
});
await context.addCookies([
  { name: cookieName, value: cookieValue, domain: 'localhost', path: '/', httpOnly: true },
]);
await context.addInitScript(() => {
  try { localStorage.setItem('pinly:onboarding:tour', '1'); } catch {}
});

const page = await context.newPage();
const log = (m) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${m}`);

async function waitForImages(timeout = 8000) {
  await page
    .waitForFunction(
      () => {
        const imgs = [...document.images].filter((i) => i.getBoundingClientRect().top < window.innerHeight * 1.3);
        return imgs.length > 0 && imgs.every((i) => i.complete && i.naturalWidth > 0);
      },
      null,
      { timeout },
    )
    .catch(() => {});
}

const smoothScroll = (dy) =>
  page.evaluate((d) => window.scrollBy({ top: d, behavior: 'smooth' }), dy);

const tapText = async (text, exact = true) => {
  const loc = page.getByText(text, { exact }).first();
  if (!(await loc.count())) return false;
  await loc.scrollIntoViewIfNeeded().catch(() => {});
  const box = await loc.boundingBox();
  if (!box) return false;
  await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
  return true;
};

// 1. Вход в приложение.
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(1800);
const startBtn = page.getByRole('button', { name: 'Начать сохранять' }).first();
if (await startBtn.count()) {
  await startBtn.click();
  log('вход в приложение');
}
await page.waitForTimeout(2600);
await waitForImages();

// Прогрев страницы доски: на холодном кэше переход показывает белую
// заглушку, а в ролике это белый кадр посреди сцены.
const boardId = await page.evaluate(async () => {
  try {
    const res = await fetch('/api/boards');
    const json = await res.json();
    const list = Array.isArray(json) ? json : json.boards || [];
    const found = list.find((b) => b.title === 'Ремонт в спальне');
    return found ? found.id : null;
  } catch {
    return null;
  }
});
if (boardId) {
  await page.goto(`${BASE}/board/${boardId}`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2400);
  await waitForImages();
  await page.goto(BASE, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2400);
  await waitForImages();
  log('маршрут доски прогрет');
}

// 2. Лента: несколько плавных прокруток.
for (let i = 0; i < 3; i++) {
  await smoothScroll(430);
  await page.waitForTimeout(560);
}
await smoothScroll(-900);
await page.waitForTimeout(800);
await waitForImages();
log('лента');

// 3. Открываем пин (касание, не клик мышью).
const pinLink = page.locator('a[href*="/pin/wc-"], a[href*="/pin/ov-"]').first();
if (await pinLink.count()) {
  await pinLink.scrollIntoViewIfNeeded();
  await page.waitForTimeout(600);
  const box = await pinLink.boundingBox();
  if (box) {
    await page.touchscreen.tap(box.x + box.width / 2, box.y + Math.min(120, box.height / 2));
    log('открыт пин');
  }
}
await page.waitForTimeout(2600);
await waitForImages();
await page.waitForTimeout(700);

// 4. Сохранение одним касанием.
const boardTrigger = page.locator('button[aria-label^="Доска для сохранения"]').first();
const quickSave = boardTrigger.locator('xpath=following-sibling::button[1]');
if ((await quickSave.textContent())?.includes('Сохранено')) {
  await quickSave.scrollIntoViewIfNeeded();
  const b = await quickSave.boundingBox();
  if (b) await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
  await page.waitForTimeout(2200);
}
if (await quickSave.count()) {
  await quickSave.scrollIntoViewIfNeeded();
  const b = await quickSave.boundingBox();
  if (b) {
    await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
    log('сохранено в один клик');
  }
}
await page.waitForTimeout(1600);

// 5. Выбор доски из списка.
if (await boardTrigger.count()) {
  await boardTrigger.scrollIntoViewIfNeeded();
  const b = await boardTrigger.boundingBox();
  if (b) await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
}
await page.waitForTimeout(1200);
const boardItem = page.getByRole('menuitemcheckbox').filter({ hasText: 'Ремонт в спальне' }).first();
if (await boardItem.count()) {
  await boardItem.scrollIntoViewIfNeeded();
  const b = await boardItem.boundingBox();
  if (b) await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
  log('выбрана доска');
}
await page.waitForTimeout(1600);

// 6. Ваши доски.
let boardsOk = false;
const navBoards = page.getByRole('link', { name: 'Доски', exact: true }).first();
if (await navBoards.count()) {
  const b = await navBoards.boundingBox();
  if (b) {
    await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
    boardsOk = true;
  }
}
if (!boardsOk) {
  await page.goto(`${BASE}/boards`, { waitUntil: 'domcontentloaded' });
}
await page.waitForTimeout(2600);
await waitForImages();
await page.waitForTimeout(800);
log('раздел «Доски»');

// 7. Доска «Ремонт в спальне».
const boardLink = page.getByText('Ремонт в спальне', { exact: true }).first();
if (await boardLink.count()) {
  await boardLink.scrollIntoViewIfNeeded();
  const b = await boardLink.boundingBox();
  if (b) await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
  log('открыта доска');
}
await page.waitForTimeout(3000);
await waitForImages();
await page.waitForTimeout(1000);

// 8. «Поделиться» —Showing: доска уходит по ссылке.
const shareBtn = page.getByRole('button', { name: /Поделиться/i }).first();
if (await shareBtn.count()) {
  const b = await shareBtn.boundingBox();
  if (b) {
    await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2);
    log('нажато «Поделиться»');
  }
}
await page.waitForTimeout(2200);
await smoothScroll(240);
await page.waitForTimeout(1200);

await context.close();
await browser.close();

const videos = fs.readdirSync(OUT_DIR).filter((f) => f.endsWith('.webm'));
if (!videos.length) {
  console.error('видео не записано');
  process.exit(1);
}
fs.renameSync(path.join(OUT_DIR, videos[0]), path.join(OUT_DIR, 'pinly-ui-phone.webm'));
console.log('готово:', path.join(OUT_DIR, 'pinly-ui-phone.webm'));
