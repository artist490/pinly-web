"use client";

// Куча предметов с настоящей физикой в собственном «вольере» на профиле:
// каждый предмет — твёрдое тело Matter.js и DOM-картинка, которая в каждом
// кадре двигается через transform.
//
// Перетаскивать предметы нельзя: курсор не «тащит» их, drag-логики нет
// вовсе. Удержание — отдельная механика: держишь предмет ~250 мс, и он
// начинает размножаться — каждые ~140 мс рядом рождается копия: настоящее
// физическое тело, которое подбрасывается вверх и падает обратно поверх
// кучи. Куча растёт горкой выше сцены: сцена лежит за контентом страницы
// (z-index -1), поэтому горка видна только в пустых местах без интерфейса.
// Быстрый клик без удержания — только лёгкий отклик, никакого спавна.
//
// Копии живут в том же мире Matter.js и том же слое, что и исходные
// предметы: appendChild ставит их последними в DOM, поэтому свежая копия
// всегда рисуется поверх остальных. Лимита на копии нет: как только все
// тела засыпают, шаг физики пропускается целиком, а спящие предметы не
// получают ни пересчёта, ни записи transform — сотни копий не роняют кадр.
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
// Подброс новой копии: вверх и чуть вбок, чтобы она вылетела из стопки и
// упала обратно на растущий холм. Разброс небольшой — копии складываются
// в горку над точкой удержания, а не раскатываются по всему полу.
// Скорости — в единицах Matter.js (px за шаг 60 Гц).
const COPY_POP_VY = 2.6;
const COPY_VX_SPREAD = 0.8;
const COPY_SPIN = 0.08;
// Копия рождается на предмет над источником: падает точно на вершину холма.
const COPY_DROP = 1.2;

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
  /** Копия, рождённая удержанием: учитывается счётчиком «Убрать копии». */
  isCopy: boolean;
  /** В каком слое рисуется предмет: обычном или слое горки. */
  host: HTMLElement;
  /** Вертикальная добавка координат для слоя горки (см. pile-mountain). */
  yShift: number;
  /** У предмета сейчас есть слой композитора (will-change: transform). */
  composited: boolean;
  lastTransform: string;
};

export function PhysicsPile() {
  const layerRef = useRef<HTMLDivElement>(null);
  // Кнопка «Очистить фон» живёт в React, а копии — в императивном слое:
  // мост через ref, чтобы клик не перезапускал физику сцены.
  const clearRef = useRef<() => void>(() => {});
  // Человек, выключивший анимацию, должен всё равно видеть игрушки — просто
  // без физики и размножения. Режим известен заранее, а не «null до проверки».
  const [reduced, setReduced] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [copyCount, setCopyCount] = useState(0);

  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    // prefers-reduced-motion: физика, дрожь и размножение — чистое движение;
    // при выключенной анимации слой не запускаем вовсе.
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const engine = Engine.create({
      enableSleeping: true,
      // Дефолтные итерации: с сотнями тел каждая лишняя итерация заметна.
      positionIterations: 6,
      velocityIterations: 4,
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
    // Живые копии в куче: считает removeItem и спавн, кормит счётчик бейджа.
    let copyAlive = 0;

    // Слой горки: копии рендерятся сюда — слой уходит отрицательным z-index
    // за контент страницы, поэтому куча видна только в пустых местах без
    // интерфейса. Исходные предметы остаются в обычном слое сцены и работают
    // с кликами как раньше.
    const mountain = document.createElement("div");
    mountain.className = "pile-mountain";
    mountain.setAttribute("aria-hidden", "true");
    // Родитель слоя — секция сцены, она всегда есть к моменту эффекта.
    layer.parentElement?.appendChild(mountain);

    // Копии — полноценные тела в том же мире: рождаются из удерживаемого
    // предмета, подбрасываются вверх и падают обратно поверх кучи. Свежая
    // копия добавляется в конец слоя, поэтому рисуется поверх остальных.

    const spawnPhysicsCopy = (source: Item) => {
      const { x, y } = source.body.position;
      // Переполненный солвер может выдать NaN у зажатого тела — вместо слома
      // мира копия рождается сверху по центру и падает на горку как обычно.
      const sx = Number.isFinite(x) ? x : W / 2;
      const sy = Number.isFinite(y) ? y : -80;
      // Вершина холма над точкой удержания: каждая копия падает на текущий
      // верх кучи, поэтому горка растёт вверх, а не раскатывается по полу.
      let hillTop = sy;
      const reach = source.size * 2.2;
      for (const it of items) {
        const p = it.body.position;
        if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
        if (Math.abs(p.x - sx) < reach) {
          const t = p.y - it.h / 2;
          if (t < hillTop) hillTop = t;
        }
      }
      const item = addItem({
        src: source.src,
        itemSize: source.size * (0.8 + Math.random() * 0.35),
        x: sx + (Math.random() - 0.5) * source.size * 0.8,
        y: Math.max(24, hillTop - source.size * COPY_DROP),
        vx: (Math.random() - 0.5) * COPY_VX_SPREAD * 2,
        vy: -COPY_POP_VY - Math.random() * 1.2,
        spin: (Math.random() - 0.5) * COPY_SPIN * 2,
        isCopy: true,
      });
      if (!item) return;
      copyAlive += 1;
      setCopyCount(copyAlive);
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
        // Потолка нет: подброшенная копия улетает выше сцены и свободно
        // падает обратно (сверху её скрадывает маска слоя — это мягче рамки).
        Bodies.rectangle(W / 2, floorY + 30, W + 400, 60, { isStatic: true, friction: 0.9, restitution: 0 }),
        // Боковые стены во всю высоту: без этого куча, выросшая выше стен,
        // стекала бы вбок за вольер, и render() удалял убежавшие тела.
        Bodies.rectangle(-30, (floorY - 20000) / 2, 60, floorY + 20000, { isStatic: true, friction: 0.4, restitution: 0 }),
        Bodies.rectangle(W + 30, (floorY - 20000) / 2, 60, floorY + 20000, { isStatic: true, friction: 0.4, restitution: 0 }),
      );
      Composite.add(engine.world, statics);
    };

    const applyTransform = (item: Item, now: number) => {
      // Спящий предмет не двигается: не перестраиваем и не пишем transform.
      // Пульс быстрого клика — исключение: он меняет масштаб без физики.
      const asleep = item.body.isSleeping && now >= item.pulseUntil;
      // Слой композитора нужен только движущемуся предмету: уснул — сняли,
      // проснулся — выдали. Постоянные слои у всей кучи дороги в композитинге.
      if (item.composited === asleep) {
        item.composited = !asleep;
        item.el.style.willChange = asleep ? "auto" : "transform";
      }
      if (asleep && item.lastTransform) return;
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
      const transform = `translate3d(${(x - halfW).toFixed(1)}px, ${(y - halfH + item.yShift).toFixed(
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
      if (item.isCopy) {
        copyAlive = Math.max(0, copyAlive - 1);
        setCopyCount(copyAlive);
      }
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
      /** Копия, рождённая удержанием: рисуется поверх и участвует в лимите. */
      isCopy?: boolean;
    }): Item | null => {
      const { src, itemSize, x, y } = opts;
      const d = dims.get(src) ?? { w: 1, h: 1 };
      const ratio = d.w / d.h;
      const vw = ratio >= 1 ? itemSize : itemSize * ratio;
      const vh = ratio >= 1 ? itemSize / ratio : itemSize;
      const bw = vw * 0.82;
      const bh = vh * 0.82;

      const el = document.createElement("img");
      el.className = opts.isCopy ? "pile-item pile-item-copy" : "pile-item";
      el.src = src;
      el.alt = "";
      el.draggable = false;
      el.style.width = `${vw}px`;
      el.style.height = `${vh}px`;
      // Смещение слоёв считаем по факту: верх горки на 1500px + 56px выше
      // верха слоя сцены, но привязка к CSS-константам хрупкая.
      const yShift = opts.isCopy
        ? layer.getBoundingClientRect().top - mountain.getBoundingClientRect().top
        : 0;
      (opts.isCopy ? mountain : layer).appendChild(el);

      const body = Bodies.rectangle(x, y, bw, bh, {
        // Слабый отскок: куча собирается живой, но без микродрожи, которая
        // не даёт телам заснуть и держит слои композитора навсегда.
        restitution: 0.02,
        // Высокое трение и малая фаска: предметы меньше катятся, и куча
        // складывается крутой горкой, а не расползается низким слоем.
        friction: 0.95,
        frictionStatic: 1.2,
        frictionAir: 0.015,
        density: 0.0012,
        chamfer: { radius: Math.max(3, Math.min(bw, bh) * 0.15) },
        // Засыпание после ~0.4 с тишины: чем раньше мир уснёт, тем раньше
        // слои схлопнутся в один контейнер с тенью.
        sleepThreshold: 24,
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
        // Копия при рождении коротко «пульсирует», как будто отрывается.
        pulseUntil: opts.isCopy ? performance.now() + 320 : 0,
        isCopy: opts.isCopy ?? false,
        host: opts.isCopy ? mountain : layer,
        yShift,
        composited: false,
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
          spawnPhysicsCopy(item);
          item.spawnTimer = window.setInterval(() => {
            if (!item.holding) return;
            spawnPhysicsCopy(item);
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

    // Страховка на уровне окна: если pointerup до предмета не дошёл
    // (потерянный capture, сворачивание окна, системный жест), удержание
    // залипло бы навсегда — и спавнило бы копии без конца, не давая миру
    // уснуть. Без «лопа»: это аварийный путь, а не клик.
    const windowRelease = () => {
      for (const held of items) {
        if (held.holding) releaseHold(held, false);
      }
    };
    window.addEventListener("pointerup", windowRelease, { passive: true });
    window.addEventListener("blur", windowRelease);

    // Куча живёт у нижней кромки: предметы появляются в нижней трети экрана
    // и сразу оседают в стопку, а не сыплются сверху через всю страницу.
    const spawnBatch = (count: number) => {
      if (!spritesReady) return;
      const { W, floorY } = size();
      const base = W < 640 ? 46 : 55;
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
        // Границы — только страховочные: стены во всю высоту и пол не дают
        // телам покинуть мир, а горка может расти на тысячи пикселей вверх.
        if (y > H + 4000 || y < -19900 || x < -2000 || x > W + 2000) {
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
      // Мир на полном покое: все тела спят и никто ничего не держит — шаг
      // физики пропускаем целиком. Спящие тела всё равно не двигаются,
      // а Engine.update на сотнях тел сам по себе ест кадр.
      const busy = Array.from(items).some((it) => !it.body.isSleeping);
      // Сон мира: тень переезжает с предметов на контейнер — фильтр на
      // каждом предмете держит по слою композитора, и пока мир спит, сотня
      // таких слоёв заставляет композитор перерисовывать их каждый кадр.
      if (layer.classList.contains("is-asleep") === busy) {
        layer.classList.toggle("is-asleep", !busy);
        mountain.classList.toggle("is-asleep", !busy);
      }
      let steps = 0;
      while (acc >= STEP && steps < 3) {
        if (busy) {
          stepPhysics();
          Engine.update(engine, STEP);
        }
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
    clearRef.current = () => {
      for (const item of Array.from(items)) {
        if (item.isCopy) removeItem(item);
      }
    };

    return () => {
      dead = true;
      io.disconnect();
      ro.disconnect();
      stop();
      window.removeEventListener("pointerup", windowRelease);
      window.removeEventListener("blur", windowRelease);
      for (const item of items) {
        releaseHold(item, false);
      }
      for (const id of timers) window.clearTimeout(id);
      timers.clear();
      items.clear();
      mountain.remove();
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
            {reduced ? "анимация выключена" : "удерживайте предмет — копия упадёт в кучу"}
          </span>
        )}
        {!reduced && (
          <button
            type="button"
            className="pile-badge-clear"
            disabled={copyCount === 0}
            onClick={() => clearRef.current()}
            title="Убрать копии из кучи"
          >
            Убрать копии{copyCount > 0 ? ` (${copyCount})` : ""}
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
