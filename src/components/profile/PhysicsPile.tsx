"use client";

// Куча предметов с настоящей физикой в собственном «вольере» на профиле:
// каждый предмет — твёрдое тело Matter.js и DOM-картинка, которая в каждом
// кадре двигается через transform.
//
// Перетаскивать предметы нельзя: курсор не «тащит» их, drag-логики нет
// вовсе. Удержание — отдельная механика: держишь предмет ~250 мс, и он
// начинает размножаться — каждые ~140 мс рядом рождается копия и уплывает
// на фоновый слой, который растянут на весь экран позади контента профиля
// (карточек, досок, пинов, навбара и футера). Быстрый клик без удержания —
// только лёгкий отклик, никакого спавна.
//
// Фоновый слой (pile-bg) — это position: fixed c z-index: -1 через портал в
// body: он выше фона страницы, но ниже всего контента, клики не ловит
// (pointer-events: none), а копии живут на чистом CSS (transition на входе +
// медленный дрейф), поэтому сотни копий не трогают физику и FPS.
//
// Движок держим на fixed-step аккумуляторе: на 120 Гц физика не ускоряется,
// а на 30 Гц не разваливается. Вне экрана и в фоне rAF останавливается,
// уснувшие тела не дрожат в стопке (enableSleeping).

import Matter from "matter-js";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { inSeasonWindow } from "@/lib/season";

const { Bodies, Body, Composite, Engine, Sleeping } = Matter;

// Спрайты вырезаны из одного листа (public/pile/*.png). В коде — только
// имена файлов: пропорции берутся из naturalWidth/naturalHeight, чтобы тело
// Matter.js совпадало с картинкой. Сейчас лежат новогодние игрушки: окно
// праздника — 1 декабря — 12 января (src/lib/season.ts), и куча подстраивается
// под него сама, как снег.
const WINTER_SPRITES = [
  "ornament-red", "ornament-mint", "ornament-white", "bell",
  "pinecone", "icicle", "candycane", "gingerbread-man",
  "gingerbread-star", "mandarin", "snowman", "tree",
  "gift", "mitten", "santa-hat", "star",
];
const FOOD_SPRITES = [
  "banana", "strawberry", "chocolate", "donut",
  "cookie", "lemon", "kiwi", "cherry",
  "blueberry", "peach", "avocado", "pear",
  "apple", "candy", "cupcake", "grapes",
];

const toSrcs = (names: string[]) => names.map((name) => `/pile/${name}.png`);

// statics — те же спрайты для режима без анимации: статично и без физики.
function spritesFor(now: Date = new Date()) {
  const winter = inSeasonWindow(now);
  return winter
    ? { sprites: toSrcs(WINTER_SPRITES), statics: toSrcs(WINTER_SPRITES.slice(0, 10)) }
    : { sprites: toSrcs(FOOD_SPRITES), statics: toSrcs(FOOD_SPRITES.slice(0, 10)) };
}

const SPRITES = spritesFor().sprites;
const STATIC_SPRITES = spritesFor().statics;

// Декоративные спрайты двух дальних планов. Позиции — от пола сцены: bottom
// отсчитывается вверх от линии пола, left/right — в процентах или px.
type Decor = { src: string; style: CSSProperties };
const FAR_DECOR: Decor[] = [
  { src: "/pile/pinecone.png", style: { left: "3%", bottom: 40, width: 46, transform: "rotate(-26deg)" } },
  { src: "/pile/icicle.png", style: { left: "9%", bottom: 96, width: 40, transform: "rotate(10deg)" } },
  { src: "/pile/gingerbread-star.png", style: { right: "4%", bottom: 64, width: 52, transform: "rotate(8deg)" } },
  { src: "/pile/ornament-white.png", style: { right: "11%", bottom: 120, width: 44, transform: "rotate(-14deg)" } },
];
const NEAR_DECOR: Decor[] = [
  { src: "/pile/gift.png", style: { left: "-14px", bottom: -8, width: 132, transform: "rotate(-8deg)" } },
  { src: "/pile/gingerbread-man.png", style: { right: "-10px", bottom: -6, width: 116, transform: "rotate(9deg)" } },
];

const STEP = 1000 / 60;
// ── механика удержания ────────────────────────────────────────────────────
// Порог, после которого удержание превращается в спавн: короче — это клик.
const HOLD_START_MS = 250;
// Интервал рождения копий, пока палец/мышь на предмете.
const SPAWN_INTERVAL_MS = 140;
// ── фоновый слой ──────────────────────────────────────────────────────────
// Верхний лимит копий на фоне: дальше старые плавно заменяются новыми,
// чтобы долгое удержание не съедало память и не роняло FPS.
const BG_MAX = 120;
// Границы размера копии на фоне (по большей стороне), px.
const BG_SIZE_MIN = 26;
const BG_SIZE_MAX = 110;
// Отступ копий от краёв вьюпорта: без него крайние уходят под скроллбар.
const BG_PADDING = 10;

type Item = {
  el: HTMLImageElement;
  body: Matter.Body;
  /** Максимальная сторона картинки на сцене. */
  size: number;
  /** Реальные ширина и высота на экране (с сохранением пропорций спрайта). */
  w: number;
  h: number;
  src: string;
  /** ms-отметка нажатия: из неё растёт дрожь удержания. */
  pressStart: number | null;
  /** Удержание активно: идёт (или вот-вот начнётся) спавн копий. */
  holding: boolean;
  /** Таймер порога удержания и цикл спавна — гасятся вместе с нажатием. */
  holdTimer: number | null;
  spawnTimer: number | null;
  /** Короткий отклик на быстрый клик: плавный «пульс» без спавна. */
  pulseUntil: number;
  lastTransform: string;
};

type BgCopy = { el: HTMLSpanElement; img: HTMLImageElement };

export function PhysicsPile() {
  const layerRef = useRef<HTMLDivElement>(null);
  // Кнопка «Очистить фон» живёт в React, а копии — в императивном слое:
  // мост через ref, чтобы клик не перезапускал физику сцены.
  const clearRef = useRef<() => void>(() => {});
  // Человек, выключивший анимацию, должен всё равно видеть игрушки — просто
  // без физики и размножения. Режим известен заранее, а не «null до проверки».
  const [reduced, setReduced] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [bgCount, setBgCount] = useState(0);

  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    // prefers-reduced-motion: физика, дрожь и размножение — чистое движение;
    // при выключенной анимации слой не запускаем вовсе.
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const engine = Engine.create({
      enableSleeping: true,
      positionIterations: 8,
      velocityIterations: 6,
      constraintIterations: 2,
    });
    engine.gravity.y = 1;

    const items = new Set<Item>();
    const timers = new Set<number>();
    const statics: Matter.Body[] = [];
    const dims = new Map<string, { w: number; h: number }>();
    let spritesReady = false;
    let raf = 0;
    let visible = true;
    let dead = false;
    let replenishPending = false;
    let prev = performance.now();
    let acc = 0;

    // ── фоновый слой: fixed на весь вьюпорт, позади всего контента ─────────
    // Портал в body, чтобы выйти из stacking-контекста сцены (isolation).
    // z-index: -1 ставит слой над фоном страницы, но под всеми обычными
    // элементами; pointer-events: none — клики проходят насквозь.
    const bgHost = document.createElement("div");
    bgHost.className = "pile-bg";
    bgHost.setAttribute("aria-hidden", "true");
    document.body.appendChild(bgHost);
    const bgCopies: BgCopy[] = [];
    let bgAlive = 0;

    const bgLeave = (copy: BgCopy) => {
      // Плавный уход: класс вешает прозрачность и уменьшение, DOM чистим после.
      copy.el.classList.add("is-leaving");
      const id = window.setTimeout(() => {
        timers.delete(id);
        copy.el.remove();
      }, 500);
      timers.add(id);
    };

    const bgRemoveOldest = () => {
      const oldest = bgCopies.shift();
      if (oldest) bgLeave(oldest);
      bgAlive = Math.max(0, bgAlive - 1);
      setBgCount(bgAlive);
    };

    const bgClear = () => {
      while (bgCopies.length) {
        const copy = bgCopies.pop();
        if (copy) bgLeave(copy);
      }
      bgAlive = 0;
      setBgCount(0);
    };

    const spawnBgCopy = (source: Item) => {
      // Источник мог улететь за экран или слой скрыт — координаты пустые.
      const rect = source.el.getBoundingClientRect();
      if (!rect.width || !rect.height) return;

      // Лимит: вместо остановки спавна плавно заменяем самые старые копии —
      // поток визуально не прерывается, память не растёт.
      if (bgCopies.length >= BG_MAX) bgRemoveOldest();

      const base = Math.min(
        BG_SIZE_MAX,
        Math.max(BG_SIZE_MIN, source.size * (0.75 + Math.random() * 0.5)),
      );
      const dim = dims.get(source.src) ?? { w: 1, h: 1 };
      const ratio = dim.w / dim.h;
      const vw = ratio >= 1 ? base : base * ratio;
      const vh = ratio >= 1 ? base / ratio : base;

      const vwFull = window.innerWidth;
      const vhFull = window.innerHeight;
      // Цель — случайная точка фона: копии заполняют весь экран, а не кучу.
      const tx = BG_PADDING + Math.random() * Math.max(1, vwFull - vw - BG_PADDING * 2);
      const ty = BG_PADDING + Math.random() * Math.max(1, vhFull - vh - BG_PADDING * 2);

      const el = document.createElement("span");
      el.className = "pile-bg-item";
      el.style.left = `${tx}px`;
      el.style.top = `${ty}px`;
      // Старт: из точки удержания, крошечным и прозрачным — reflow ниже
      // запускает плавный разлёт к целевой точке.
      el.style.transform = `translate(${rect.left + rect.width / 2 - tx}px, ${
        rect.top + rect.height / 2 - ty
      }px) scale(0.25)`;
      el.style.opacity = "0";

      const img = document.createElement("img");
      img.src = source.src;
      img.alt = "";
      img.draggable = false;
      img.style.width = `${vw}px`;
      img.style.height = `${vh}px`;
      // Дрейф и наклон — на CSS-переменных: у каждой копии свои амплитуда,
      // скорость и фаза, поэтому фон «дышит» без единого общего таймера.
      img.style.setProperty("--rot", `${(Math.random() - 0.5) * 56}deg`);
      img.style.setProperty("--float-x", `${(Math.random() - 0.5) * 72}px`);
      img.style.setProperty("--float-y", `${(Math.random() - 0.5) * 88}px`);
      img.style.setProperty("--float-dur", `${(6 + Math.random() * 6).toFixed(2)}s`);
      img.style.setProperty("--float-delay", `-${(Math.random() * 6).toFixed(2)}s`);
      el.appendChild(img);
      bgHost.appendChild(el);

      // Reflow — и копия перелетает из точки удержания на своё место фона.
      void el.offsetWidth;
      el.style.transition = "transform 760ms cubic-bezier(0.2, 0.7, 0.3, 1), opacity 480ms ease-out";
      el.style.transform = "translate(0, 0) scale(1)";
      el.style.opacity = "";

      bgCopies.push({ el, img });
      bgAlive += 1;
      setBgCount(bgAlive);
    };

    // Размеры вольера: физика живёт внутри него, а не в окне браузера.
    let W = 1;
    let H = 1;
    // false — вольер сейчас скрыт (сцена свёрнута): размеры не трогаем, иначе
    // мир схлопнется до нуля и предметы свалятся в одну точку.
    const measure = () => {
      const w = layer.clientWidth;
      const h = layer.clientHeight;
      if (!w || !h) return false;
      W = w;
      H = h;
      return true;
    };
    measure();
    const size = () => ({ W, H, floorY: H });

    const rebuildStatics = () => {
      const { W, floorY } = size();
      if (statics.length) Composite.remove(engine.world, statics);
      statics.length = 0;
      statics.push(
        // Потолок: куча не взлетает выше сцены и не заходит на контент над ней.
        Bodies.rectangle(W / 2, -30, W + 400, 60, { isStatic: true, friction: 0.6, restitution: 0 }),
        Bodies.rectangle(W / 2, floorY + 30, W + 400, 60, { isStatic: true, friction: 0.9, restitution: 0 }),
        Bodies.rectangle(-30, floorY / 2, 60, floorY + 600, { isStatic: true, friction: 0.4, restitution: 0 }),
        Bodies.rectangle(W + 30, floorY / 2, 60, floorY + 600, { isStatic: true, friction: 0.4, restitution: 0 }),
      );
      Composite.add(engine.world, statics);
    };

    const applyTransform = (item: Item, now: number) => {
      const { x, y } = item.body.position;
      const halfW = item.w / 2;
      const halfH = item.h / 2;
      let scale = 1;
      // Отклик на быстрый клик: один мягкий пульс без спавна.
      if (now < item.pulseUntil) {
        const t = (item.pulseUntil - now) / 260;
        scale += 0.14 * Math.sin(t * Math.PI);
      } else if (item.holding && item.pressStart !== null) {
        // Живая дрожь удержания: предмет «просится» размножаться.
        scale += 0.05 + Math.sin(now / 20) * 0.03;
      }
      const transform = `translate3d(${(x - halfW).toFixed(1)}px, ${(y - halfH).toFixed(
        1,
      )}px, 0) rotate(${item.body.angle.toFixed(3)}rad) scale(${scale.toFixed(3)})`;
      if (transform !== item.lastTransform) {
        item.lastTransform = transform;
        item.el.style.transform = transform;
      }
    };

    const removeItem = (item: Item) => {
      releaseHold(item, false);
      Composite.remove(engine.world, item.body);
      item.el.remove();
      items.delete(item);
    };

    const showPop = (x: number, y: number, itemSize: number) => {
      const r = Math.max(10, itemSize * 0.32);
      const pop = document.createElement("span");
      pop.className = "pile-pop";
      pop.style.left = `${x - r}px`;
      pop.style.top = `${y - r}px`;
      pop.style.width = `${r * 2}px`;
      pop.style.height = `${r * 2}px`;
      layer.appendChild(pop);
      const id = window.setTimeout(() => {
        timers.delete(id);
        pop.remove();
      }, 420);
      timers.add(id);
    };

    /** Погасить удержание: таймы спавна, дрожь, подсветка. */
    const releaseHold = (item: Item, pulse: boolean) => {
      if (item.holdTimer !== null) {
        window.clearTimeout(item.holdTimer);
        item.holdTimer = null;
      }
      if (item.spawnTimer !== null) {
        window.clearInterval(item.spawnTimer);
        item.spawnTimer = null;
      }
      item.holding = false;
      item.pressStart = null;
      delete item.el.dataset.holding;
      if (pulse) item.pulseUntil = performance.now() + 260;
    };

    const addItem = (opts: {
      src: string;
      itemSize: number;
      x: number;
      y: number;
      vx?: number;
      vy?: number;
      spin?: number;
    }): Item | null => {
      const { src, itemSize, x, y } = opts;
      const d = dims.get(src) ?? { w: 1, h: 1 };
      const ratio = d.w / d.h;
      const vw = ratio >= 1 ? itemSize : itemSize * ratio;
      const vh = ratio >= 1 ? itemSize / ratio : itemSize;
      const bw = vw * 0.82;
      const bh = vh * 0.82;

      const el = document.createElement("img");
      el.className = "pile-item";
      el.src = src;
      el.alt = "";
      el.draggable = false;
      el.style.width = `${vw}px`;
      el.style.height = `${vh}px`;
      layer.appendChild(el);

      const body = Bodies.rectangle(x, y, bw, bh, {
        restitution: 0.05,
        friction: 0.7,
        frictionStatic: 0.85,
        frictionAir: 0.015,
        density: 0.0012,
        chamfer: { radius: Math.max(4, Math.min(bw, bh) * 0.28) },
        sleepThreshold: 45,
      });
      Composite.add(engine.world, body);
      if (opts.vx || opts.vy) {
        Body.setVelocity(body, { x: opts.vx ?? 0, y: opts.vy ?? 0 });
      }
      if (opts.spin) Body.setAngularVelocity(body, opts.spin);

      const item: Item = {
        el,
        body,
        size: itemSize,
        w: vw,
        h: vh,
        src,
        pressStart: null,
        holding: false,
        holdTimer: null,
        spawnTimer: null,
        pulseUntil: 0,
        lastTransform: "",
      };
      items.add(item);
      // Позиция ставится сразу, а не в первом кадре рендера: пока слой не
      // виден (экран выше вольера), rAF остановлен, и без этого все предметы
      // лежали бы одной стопкой в углу.
      applyTransform(item, performance.now());

      el.addEventListener("pointerdown", (e) => {
        // Перетаскивания нет и не будет: нажатие включает только удержание.
        if (e.button !== 0 || item.holding) return;
        e.preventDefault();
        try {
          el.setPointerCapture(e.pointerId);
        } catch {
          // Синтетический pointerId без активного указателя — удержание всё
          // равно должно работать, capture нужен лишь для выхода за край.
        }
        item.pressStart = performance.now();
        item.holding = true;
        el.dataset.holding = "true";
        Sleeping.set(item.body, false);
        // Порог удержания: до него это просто клик, после — начинается спавн.
        item.holdTimer = window.setTimeout(() => {
          item.holdTimer = null;
          if (!item.holding) return;
          spawnBgCopy(item);
          item.spawnTimer = window.setInterval(() => {
            if (!item.holding) return;
            spawnBgCopy(item);
          }, SPAWN_INTERVAL_MS);
        }, HOLD_START_MS);
      });
      const release = () => {
        if (!item.holding) return;
        const quickClick = item.pressStart !== null && performance.now() - item.pressStart < HOLD_START_MS;
        releaseHold(item, quickClick);
        if (quickClick) {
          const { x, y } = item.body.position;
          showPop(x, y, item.size);
        }
      };
      el.addEventListener("pointerup", release);
      el.addEventListener("pointercancel", release);
      el.addEventListener("lostpointercapture", release);
      el.addEventListener("contextmenu", (e) => e.preventDefault());

      return item;
    };

    // Куча живёт у нижней кромки: предметы появляются в нижней трети экрана
    // и сразу оседают в стопку, а не сыплются сверху через всю страницу.
    const spawnBatch = (count: number) => {
      if (!spritesReady) return;
      const { W, floorY } = size();
      const base = W < 640 ? 40 : 48;
      // Предметы падают в узкую полосу у середины пола: раскладывать их
      // ровным рядом вдоль всей ширины нельзя — это выглядит как витрина,
      // а не куча. Небольшой разброс оставляет место для естественной стопки.
      const strip = Math.min(W * 0.62, W - 32);
      const left = (W - strip) / 2;
      const drop = Math.min(150, floorY * 0.55);
      for (let i = 0; i < count; i++) {
        const sprite = SPRITES[Math.floor(Math.random() * SPRITES.length)];
        const itemSize = base + Math.random() * base * 0.6;
        const x = left + itemSize / 2 + Math.random() * Math.max(1, strip - itemSize);
        const y = floorY - itemSize * 0.5 - Math.random() * drop;
        addItem({
          src: sprite,
          itemSize,
          x,
          y,
          vx: (Math.random() - 0.5) * 1.6,
          spin: (Math.random() - 0.5) * 0.12,
        });
      }
    };

    const initialCount = () => {
      const { W, H } = size();
      // На узком вольере меньше предметов, но и на телефоне он не пустой.
      return Math.max(10, Math.min(26, Math.round((W * Math.max(H, 120)) / 7200)));
    };

    rebuildStatics();

    // Размеры спрайтов нужны до создания тел: иначе физика считала бы все
    // предметы квадратными и банан сталкивался бы пустыми углами.
    Promise.all(
      SPRITES.map(
        (src) =>
          new Promise<void>((resolve) => {
            const probe = new Image();
            probe.onload = () => {
              const w = probe.naturalWidth || 1;
              const h = probe.naturalHeight || 1;
              dims.set(src, { w, h });
              resolve();
            };
            probe.onerror = () => {
              dims.set(src, { w: 1, h: 1 });
              resolve();
            };
            probe.src = src;
          }),
      ),
    ).then(() => {
      if (dead) return;
      spritesReady = true;
      spawnBatch(initialCount());
    });

    const stepPhysics = () => {
      for (const item of Array.from(items)) {
        if (!item.holding || item.pressStart === null) continue;
        // Дрожь удержания: слабая и ровная — предмет «живой», но не рвётся.
        Sleeping.set(item.body, false);
        const m = item.body.mass;
        Body.applyForce(item.body, item.body.position, {
          x: (Math.random() * 2 - 1) * m * 0.0012,
          y: (Math.random() * 2 - 1) * m * 0.0004,
        });
      }
    };

    const render = (now: number) => {
      const { W, H } = size();
      for (const item of items) {
        const { x, y } = item.body.position;
        if (y > H + 240 || y < -400 || x < -240 || x > W + 240) {
          removeItem(item);
          continue;
        }
        applyTransform(item, now);
      }

      // Предметы не разрушаются, но могли бы вылететь за вольер — на этот
      // случай подсыпаем свежую порцию, чтобы сцена не осталась пустой.
      if (spritesReady && items.size <= 4 && !replenishPending) {
        replenishPending = true;
        const id = window.setTimeout(() => {
          timers.delete(id);
          replenishPending = false;
          if (!dead && items.size <= 4) spawnBatch(Math.min(12, initialCount()));
        }, 700);
        timers.add(id);
      }
    };

    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      acc += Math.min(now - prev, 50);
      prev = now;
      let steps = 0;
      while (acc >= STEP && steps < 3) {
        stepPhysics();
        Engine.update(engine, STEP);
        acc -= STEP;
        steps++;
      }
      if (steps === 3) acc = 0;
      render(now);
    };

    const start = () => {
      if (raf) return;
      prev = performance.now();
      acc = 0;
      raf = requestAnimationFrame(loop);
    };
    const stop = () => {
      if (!raf) return;
      cancelAnimationFrame(raf);
      raf = 0;
    };

    const io = new IntersectionObserver(
      (entries) => {
        visible = entries[0]?.isIntersecting ?? true;
        if (visible) start();
        else stop();
      },
      // Запас снизу: вольер довольно низкий, и без rootMargin физика
      // стартовала бы только после того, как он уже показался.
      { threshold: 0.01, rootMargin: "300px 0px" },
    );
    io.observe(layer);

    const ro = new ResizeObserver(() => {
      if (!measure()) return;
      rebuildStatics();
      const { W, floorY } = size();
      for (const item of items) {
        const { x, y } = item.body.position;
        const cx = Math.min(Math.max(x, 16), W - 16);
        const cy = Math.min(Math.max(y, 24), floorY - 16);
        if (cx !== x || cy !== y) {
          Sleeping.set(item.body, false);
          Body.setPosition(item.body, { x: cx, y: cy });
          Body.setVelocity(item.body, { x: 0, y: 0 });
        }
      }
    });
    ro.observe(layer);

    start();
    clearRef.current = bgClear;

    return () => {
      dead = true;
      io.disconnect();
      ro.disconnect();
      stop();
      for (const item of items) {
        releaseHold(item, false);
      }
      for (const id of timers) window.clearTimeout(id);
      timers.clear();
      bgClear();
      bgHost.remove();
      items.clear();
      layer.replaceChildren();
      Composite.clear(engine.world, false, true);
      Engine.clear(engine);
    };
  }, []);

  // Режим без анимации: та же полка, но предметы просто лежат рядом.
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setReduced(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const decor = (items: Decor[], className: string) => (
    <div className={className} aria-hidden="true">
      {items.map((d) => (
        // eslint-disable-next-line @next/next/no-img-element -- декоративные спрайты из public
        <img key={d.src} src={d.src} alt="" draggable={false} style={d.style} />
      ))}
    </div>
  );

  return (
    <section className={`pile-stage${collapsed ? " is-collapsed" : ""}`} aria-label="Передышка">
      {decor(FAR_DECOR, "pile-decor pile-decor-far")}
      {reduced ? (
        <div className="pile-layer pile-layer-static" aria-hidden="true">
          {STATIC_SPRITES.map((src) => (
            // eslint-disable-next-line @next/next/no-img-element -- маленькие статичные спрайты
            <img key={src} className="pile-item" src={src} alt="" draggable={false} />
          ))}
        </div>
      ) : (
        <div ref={layerRef} className="pile-layer" aria-hidden="true" />
      )}
      {decor(NEAR_DECOR, "pile-decor pile-decor-near")}
      <div className="pile-badge">
        <span className="pile-badge-dot" aria-hidden="true" />
        <span className="pile-badge-title">Передышка</span>
        {!collapsed && (
          <span className="pile-badge-note">
            {reduced ? "анимация выключена" : "удерживайте предмет — копии уйдут на фон"}
          </span>
        )}
        {!reduced && (
          <button
            type="button"
            className="pile-badge-clear"
            disabled={bgCount === 0}
            onClick={() => clearRef.current()}
            title="Убрать копии с фона"
          >
            Очистить{bgCount > 0 ? ` (${bgCount})` : ""}
          </button>
        )}
        <button
          type="button"
          className="pile-badge-toggle"
          aria-expanded={!collapsed}
          onClick={() => setCollapsed((c) => !c)}
        >
          {collapsed ? "Показать" : "Свернуть"}
        </button>
      </div>
    </section>
  );
}
