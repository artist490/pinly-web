// Снимает кадры ролика через Playwright: страница получает renderAt(t) и
// отдаёт готовый кадр. Никакой анимации в браузере — только детерминированный
// рендер по времени.
//
// Запуск: node docs/promo/ad/render.mjs --format=master --fps=30

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const args = Object.fromEntries(
  process.argv.slice(2).map((a) => {
    const [k, v] = a.replace(/^--/, '').split('=');
    return [k, v ?? 'true'];
  }),
);

const FORMAT = args.format || 'master';
const FPS = Number(args.fps || (FORMAT === '4k' ? 60 : 30));
const SIZES = {
  master: [1920, 1080],
  vertical: [1080, 1920],
  square: [1080, 1080],
  '4k': [3840, 2160],
};
const DURATION = { master: 30, vertical: 15, square: 15, '4k': 30 }[FORMAT] || 30;
const [W, H] = SIZES[FORMAT] || SIZES.master;

const OUT_DIR =
  args.out || path.join(process.env.TEMP || 'C:/Users/Artem/AppData/Local/Temp', `pinly-frames-${FORMAT}`);
fs.mkdirSync(OUT_DIR, { recursive: true });

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2',
  '.wav': 'audio/wav',
};

const server = http.createServer((req, res) => {
  const url = decodeURIComponent((req.url || '/').split('?')[0]);
  const rel = url === '/' ? '/index.html' : url;
  const file = path.join(HERE, rel);
  if (!file.startsWith(HERE) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    res.writeHead(404).end('not found');
    return;
  }
  res.writeHead(200, { 'Content-Type': MIME[path.extname(file)] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(res);
});

await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const port = server.address().port;
console.log(`сервер: http://127.0.0.1:${port}/index.html?format=${FORMAT}`);

const browser = await chromium.launch({ args: ['--use-gl=angle', '--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });

const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => {
  if (m.type() === 'error') errors.push(m.text());
});

await page.goto(`http://127.0.0.1:${port}/index.html?format=${FORMAT}`, { waitUntil: 'load' });
await page.waitForFunction(() => window.__ready === true, null, { timeout: 120000 });
console.log('страница готова');

// Проверка воспроизводимости: два рендера одного момента должны совпасть.
const twice = await page.evaluate(() => {
  window.renderAt(7.5);
  const a = document.querySelector('canvas').toDataURL('image/png');
  window.renderAt(2.0);
  window.renderAt(7.5);
  const b = document.querySelector('canvas').toDataURL('image/png');
  return { same: a === b, len: a.length };
});
console.log('воспроизводимость кадра:', twice.same ? 'ок' : 'РАСХОЖДЕНИЕ');
if (!twice.same) errors.push('кадр 7.5s не воспроизводится');

const total = Math.round(DURATION * FPS);
const started = Date.now();
for (let i = 0; i < total; i++) {
  const t = i / FPS;
  await page.evaluate((tt) => window.renderAt(tt), t);
  const file = path.join(OUT_DIR, `${String(i).padStart(5, '0')}.jpg`);
  await page.screenshot({ path: file, type: 'jpeg', quality: 96, animations: 'disabled' });
  if (i % 30 === 0) {
    const pct = ((i / total) * 100).toFixed(0);
    const per = (Date.now() - started) / (i + 1);
    console.log(`кадр ${i}/${total} (${pct}%), ~${((total - i) * per / 1000).toFixed(0)} с`);
  }
}

await browser.close();
server.close();

if (errors.length) {
  console.error('ошибки в странице:');
  errors.forEach((e) => console.error('  ' + e));
  process.exit(1);
}
console.log(`готово: ${total} кадров в ${OUT_DIR}`);
