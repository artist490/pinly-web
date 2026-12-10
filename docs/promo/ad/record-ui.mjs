// Запись рекламного ролика по интерфейсу Pinly.
//
// Сценарий: интро → лента → категория → страница пина → сохранение на доску →
// доски → коллаж доски → финальная карточка.
//
// Запись идёт по-настоящему, поверх живого стенда (Next + FastAPI): в кадре
// настоящий интерфейс. Подписи, курсор и финальная карточка — слой поверх
// страницы, они попадают в запись.
//
// Запуск: node docs/promo/ad/record-ui.mjs --format=master

import fs from 'node:fs';
import os from 'node:os';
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
const SIZES = {
  master: [1920, 1080],
  vertical: [1080, 1920],
  square: [1080, 1080],
};
const [W, H] = SIZES[FORMAT] || SIZES.master;
const BASE = args.base || 'http://localhost:3000';

const COOKIE_FILE = path.join(os.tmpdir(), 'pinly-cookie.txt');
if (!fs.existsSync(COOKIE_FILE)) {
  console.error('нет файла с сессией:', COOKIE_FILE);
  process.exit(1);
}
const [cookieName, cookieValue] = fs.readFileSync(COOKIE_FILE, 'utf8').trim().split('=');

const OUT_DIR = path.join(os.tmpdir(), `pinly-ui-${FORMAT}`);
fs.rmSync(OUT_DIR, { recursive: true, force: true });
fs.mkdirSync(OUT_DIR, { recursive: true });

// --- Слой поверх страницы: подписи, курсор, финальная карточка ------------
const overlay = (w, h) => `
(() => {
  if (window.__ad) return;
  const root = document.createElement('div');
  root.style.cssText = 'position:fixed;inset:0;z-index:2147483000;pointer-events:none;font-family:Geist,system-ui,sans-serif';
  document.body.appendChild(root);

  const cap = document.createElement('div');
  cap.style.cssText = [
    'position:absolute', 'left:50%', 'bottom:7%', 'transform:translateX(-50%) translateY(10px)',
    'padding:${Math.round(h * 0.024)}px ${Math.round(w * 0.028)}px', 'border-radius:999px',
    'background:rgba(255,252,246,0.95)', 'color:#241b14',
    'font-size:${Math.round(h * 0.038)}px', 'font-weight:700', 'letter-spacing:-0.02em',
    'white-space:nowrap', 'opacity:0', 'transition:opacity .4s ease, transform .4s ease',
    'box-shadow:0 18px 50px rgba(40,26,14,0.24)', 'text-align:center', 'max-width:92vw'
  ].join(';');
  root.appendChild(cap);

  const end = document.createElement('div');
  end.style.cssText = [
    'position:absolute', 'inset:0', 'display:flex', 'flex-direction:column',
    'align-items:center', 'justify-content:center', 'gap:${Math.round(h * 0.012)}px',
    'background:radial-gradient(65% 65% at 50% 50%, rgba(255,250,242,.97) 42%, rgba(255,250,242,.86) 100%)',
    'opacity:0', 'transition:opacity .9s ease'
  ].join(';');
  const logo = document.createElement('img');
  logo.src = '/brand/logo.svg';
  logo.style.cssText = 'width:${Math.round(h * 0.12)}px;height:${Math.round(h * 0.12)}px';
  const word = document.createElement('div');
  word.textContent = 'Pinly';
  word.style.cssText = 'font-size:${Math.round(h * 0.105)}px;font-weight:800;letter-spacing:-0.04em;color:#241b14';
  const slogan = document.createElement('div');
  slogan.textContent = 'Сохраняйте то, что вдохновляет.';
  slogan.style.cssText = 'font-size:${Math.round(h * 0.034)}px;font-weight:500;color:#3a2c20';
  const cta = document.createElement('div');
  cta.textContent = 'pinly.example';
  cta.style.cssText = 'margin-top:${Math.round(h * 0.008)}px;font-size:${Math.round(h * 0.022)}px;font-weight:600;color:#0f7f66;'
    + 'padding:${Math.round(h * 0.009)}px ${Math.round(w * 0.016)}px;border:2px solid rgba(15,127,102,.35);'
    + 'border-radius:999px;background:rgba(255,255,255,.72)';
  end.append(logo, word, slogan, cta);
  root.appendChild(end);

  // Свой курсор: браузерная запись не рисует системный указатель.
  const cur = document.createElement('div');
  cur.style.cssText = 'position:fixed;left:0;top:0;width:${Math.round(h * 0.014)}px;height:${Math.round(h * 0.014)}px;'
    + 'margin:${-Math.round(h * 0.007)}px 0 0 ${-Math.round(h * 0.007)}px;border-radius:50%;'
    + 'background:rgba(47,191,155,.92);box-shadow:0 0 0 4px rgba(255,255,255,.8),0 4px 14px rgba(0,0,0,.32)';
  root.appendChild(cur);
  let last = { clientX: -100, clientY: -100 };
  document.addEventListener('mousemove', (e) => {
    last = e;
    cur.style.transform = 'translate(' + e.clientX + 'px,' + e.clientY + 'px)';
  }, true);
  document.addEventListener('mousedown', (e) => {
    const r = document.createElement('div');
    r.style.cssText = 'position:fixed;left:' + e.clientX + 'px;top:' + e.clientY + 'px;'
      + 'width:${Math.round(h * 0.016)}px;height:${Math.round(h * 0.016)}px;'
      + 'margin:${-Math.round(h * 0.008)}px 0 0 ${-Math.round(h * 0.008)}px;border-radius:50%;'
      + 'border:3px solid rgba(47,191,155,.9)';
    root.appendChild(r);
    r.animate(
      [{ transform: 'scale(1)', opacity: 0.95 }, { transform: 'scale(3.6)', opacity: 0 }],
      { duration: 520, easing: 'ease-out' },
    ).onfinish = () => r.remove();
  }, true);

  let capTimer = null;
  window.__ad = {
    cap(text, ms) {
      cap.textContent = text;
      cap.style.opacity = '1';
      cap.style.transform = 'translateX(-50%) translateY(0)';
      clearTimeout(capTimer);
      if (ms) capTimer = setTimeout(() => { cap.style.opacity = '0'; cap.style.transform = 'translateX(-50%) translateY(10px)'; }, ms);
    },
    end(on) {
      end.style.opacity = on ? '1' : '0';
      // Финальная карточка сама несёт слоган — подпись под ней прячем,
      // чтобы старая надпись не просвечивала сквозь фон.
      if (on) { clearTimeout(capTimer); cap.style.opacity = '0'; cap.style.transform = 'translateX(-50%) translateY(10px)'; }
    },
    cursor(on) { cur.style.display = on ? 'block' : 'none'; },
    idle() { last = last; },
  };
})();
`;

async function ensureOverlay(page) {
  await page.evaluate(overlay(W, H));
}

// Ждём, пока видимые картинки действительно отрисуются: в записи не должно
// быть серых плейсхолдеров.
async function waitForImages(page, timeout = 9000) {
  await page
    .waitForFunction(
      () => {
        const imgs = [...document.images].filter((i) => i.getBoundingClientRect().top < window.innerHeight * 1.2);
        return imgs.length > 0 && imgs.every((i) => i.complete && i.naturalWidth > 0);
      },
      null,
      { timeout },
    )
    .catch(() => {});
}

// --- Запись ---------------------------------------------------------------
const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: W, height: H },
  deviceScaleFactor: 1,
  recordVideo: { dir: OUT_DIR, size: { width: W, height: H } },
  locale: 'ru-RU',
});
await context.addCookies([
  { name: cookieName, value: cookieValue, domain: 'localhost', path: '/', httpOnly: true },
]);
// Подсказки-обучалки показываются один раз — в ролике они только мешают.
await context.addInitScript(() => {
  try { localStorage.setItem('pinly:onboarding:tour', '1'); } catch {}
});

const page = await context.newPage();
const log = (m) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
const cap = (text, ms) => page.evaluate(([t, m]) => window.__ad.cap(t, m), [text, ms]);

// 1. Интро: бренд и стена идей.
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(2600);
await waitForImages(page);
await page.waitForTimeout(1400);
await ensureOverlay(page);
log('интро');

const startBtn = page.getByRole('button', { name: 'Начать сохранять' }).first();
if (await startBtn.count()) {
  await startBtn.click();
  log('вход в приложение');
}
await page.waitForTimeout(2200);
await waitForImages(page);
await ensureOverlay(page);

// 2. Лента: медленная прокрутка.
await cap('Лента, где живут идеи', 2600);
for (let i = 0; i < 14; i++) {
  await page.mouse.move(760 + Math.sin(i / 3) * 300, 520 + Math.cos(i / 4) * 140);
  await page.mouse.wheel(0, 120);
  await page.waitForTimeout(110);
}
await page.waitForTimeout(500);

// 3. Категория.
const chip = page.getByRole('link', { name: 'Рецепты' }).first();
if (await chip.count()) {
  await chip.click();
  log('категория «Рецепты»');
}
await page.waitForTimeout(1400);
await waitForImages(page);
await ensureOverlay(page);
await cap('Интерьер, рецепты, мода, путешествия', 2400);
await page.waitForTimeout(2600);

// 4. Страница пина.
const pinLink = page.locator('a[href*="/pin/wc-"], a[href*="/pin/ov-"]').first();
if (await pinLink.count()) {
  await pinLink.click();
  log('открыт пин');
}
await page.waitForTimeout(2200);
await waitForImages(page);
await ensureOverlay(page);
await cap('Нажмите — и вся идея перед вами', 2400);
await page.waitForTimeout(2600);

// 5. Сохранение: сначала в один клик, потом выбор конкретной доски.
const boardTrigger = page.locator('button[aria-label^="Доска для сохранения"]').first();
const quickSave = boardTrigger.locator('xpath=following-sibling::button[1]');
// Если пин уже сохранён с прошлых прогонов — сначала снимаем сохранение,
// чтобы в кадре было видно зелёную кнопку «Сохранить» и её нажатие.
if ((await quickSave.textContent())?.includes('Сохранено')) {
  await quickSave.click();
  await page.waitForTimeout(900);
}
if (await quickSave.count()) {
  await quickSave.click();
  log('сохранено в один клик');
}
await page.waitForTimeout(1200);
await ensureOverlay(page);
await cap('Сохраните на доску одним касанием', 2400);
await page.waitForTimeout(2400);

if (await boardTrigger.count()) {
  await boardTrigger.click();
  log('открыт список досок');
}
await page.waitForTimeout(1100);
await ensureOverlay(page);
await cap('Выберите доску: ремонт, поездки, ужины', 2600);
await page.waitForTimeout(600);

const boardItem = page.getByRole('menuitemcheckbox').filter({ hasText: 'Ужины на неделю' }).first();
if (await boardItem.count()) {
  await boardItem.click();
  log('выбрана доска «Ужины на неделю»');
} else {
  log('меню досок не найдено');
}
await page.waitForTimeout(1800);
await ensureOverlay(page);
await page.waitForTimeout(800);

// 6. Доски.
const boardsNav = page.getByRole('link', { name: 'Доски' }).first();
if (await boardsNav.count()) {
  await boardsNav.click();
  log('раздел «Доски»');
} else {
  await page.goto(`${BASE}/boards`, { waitUntil: 'domcontentloaded' });
}
await page.waitForTimeout(2000);
await waitForImages(page);
await page.waitForTimeout(1200);
await ensureOverlay(page);
await cap('Соберите доску для каждой мечты', 2600);
await page.waitForTimeout(2800);

// 7. Коллаж доски.
const boardLink = page.getByText('Ремонт в спальне', { exact: true }).first();
if (await boardLink.count()) {
  await boardLink.click();
  log('открыта доска');
}
await page.waitForTimeout(2200);
await waitForImages(page);
await ensureOverlay(page);
await cap('У каждой идеи — своё место', 2800);
await page.waitForTimeout(3000);

// 8. Финал.
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(2800);
await ensureOverlay(page);
await cap('Сохраняйте то, что вдохновляет.', 3400);
await page.mouse.move(1150, 640);
await page.waitForTimeout(600);
await page.evaluate(() => window.__ad.end(true));
await page.waitForTimeout(3600);

await context.close();
await browser.close();

const videos = fs.readdirSync(OUT_DIR).filter((f) => f.endsWith('.webm'));
if (!videos.length) {
  console.error('видео не записано');
  process.exit(1);
}
fs.renameSync(path.join(OUT_DIR, videos[0]), path.join(OUT_DIR, `pinly-ui-${FORMAT}.webm`));
console.log('готово:', path.join(OUT_DIR, `pinly-ui-${FORMAT}.webm`));
