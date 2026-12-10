// Проверка: сколько кадров в секунду реально отдаёт Chromium через CDP screencast.
//   node docs/promo/ad/_probe_screencast.mjs
import { chromium } from '@playwright/test';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const PAGE = pathToFileURL(path.resolve(process.cwd(), 'docs/promo/ad/premium-scene.html')).href;

const browser = await chromium.launch({ headless: false });
const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
const page = await context.newPage();
const cdp = await context.newCDPSession(page);
await page.goto(PAGE, { waitUntil: 'load' });
await page.evaluate(() => { document.body.dataset.format = 'master'; });

const stamps = [];
cdp.on('Page.screencastFrame', async (e) => {
  stamps.push(e.metadata.timestamp);
  try { await cdp.send('Page.screencastFrameAck', { sessionId: e.sessionId }); } catch {}
});
await cdp.send('Page.startScreencast', {
  format: 'jpeg', quality: 90, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1,
});
await page.waitForTimeout(4000);
await cdp.send('Page.stopScreencast');

const span = stamps[stamps.length - 1] - stamps[0];
console.log(`кадров: ${stamps.length} за ${span.toFixed(2)} c → ${(stamps.length / span).toFixed(1)} fps`);
const gaps = [];
for (let i = 1; i < stamps.length; i++) gaps.push((stamps[i] - stamps[i - 1]) * 1000);
gaps.sort((a, b) => a - b);
console.log(`медианный интервал: ${gaps[Math.floor(gaps.length / 2)].toFixed(1)} мс; p90: ${gaps[Math.floor(gaps.length * 0.9)].toFixed(1)} мс`);
await browser.close();
