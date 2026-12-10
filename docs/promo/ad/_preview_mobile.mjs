// Проба мобильного вида: скриншоты ключевых экранов в проде.
import { chromium } from '@playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const BASE = process.argv[2] || 'http://localhost:3100';
const OUT = path.join(os.tmpdir(), 'pinly-mobile-preview');
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });

const COOKIE_FILE = path.join(os.tmpdir(), 'pinly-cookie.txt');
const [cookieName, cookieValue] = fs.readFileSync(COOKIE_FILE, 'utf8').trim().split('=');

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  isMobile: true,
  hasTouch: true,
  locale: 'ru-RU',
});
await ctx.addCookies([{ name: cookieName, value: cookieValue, domain: 'localhost', path: '/', httpOnly: true }]);
await ctx.addInitScript(() => {
  try { localStorage.setItem('pinly:onboarding:tour', '1'); } catch {}
});
const page = await ctx.newPage();
const shot = async (name) => {
  await page.waitForTimeout(1200);
  await page.screenshot({ path: path.join(OUT, name + '.jpg'), quality: 88 });
};

await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(2500);
await shot('01-intro');
const start = page.getByRole('button', { name: 'Начать сохранять' }).first();
if (await start.count()) await start.click();
await page.waitForTimeout(2500);
await shot('02-feed');
const pin = page.locator('a[href*="/pin/wc-"], a[href*="/pin/ov-"]').first();
if (await pin.count()) await pin.click();
await page.waitForTimeout(2500);
await shot('03-pin');
await browser.close();
console.log('готово:', OUT);
