"use client";

// Жидкая линза: эффект Apple Liquid Glass по рецепту из статей
// (vantezzen.io, liquidglass.dev, ALEXalesha/LiquidGlass).
//
// Для каждого элемента в рантайме рисуется карта смещения (displacement map)
// по его реальному размеру и CSS-радиусу: R-канал двигает фон по X, G — по Y,
// B хранит световое кольцо кромки. Профиль кромки — дуга h(t)=√(1−(1−t)²):
// у контура производная максимальна (фон резко сжимается), вглубь — ноль.
// Карта вешается на backdrop-filter: url(#id) — его рендерит только Chromium
// (Chrome, Edge, Brave, Arc). Safari/Firefox отбрасывают такое значение
// целиком, поэтому базовое матовое стекло остаётся из класса .glass-strong.
// Карты кэшируются по (размер, радиус, band, strength) и перерисовываются
// по ResizeObserver.

import { ReactNode, useId, useLayoutEffect, useRef, useState } from "react";

type Props = {
  children: ReactNode;
  className?: string;
  as?: "div" | "header" | "nav";
  role?: string;
  // Максимальное смещение фона у кромки, px
  strength?: number;
  // Ширина зоны искажения от кромки вглубь, px
  band?: number;
};

// feDisplacementMap со scale=100: канал 0..255 кодирует сдвиг до ±50 px,
// поэтому mag кодируем как 128 + dir * mag * 127/100.
const SCALE = 100;

const mapCache = new Map<string, string>();

function buildMap(
  w: number,
  h: number,
  radius: number,
  band: number,
  strength: number,
): string {
  const W = Math.max(2, Math.round(w));
  const H = Math.max(2, Math.round(h));
  const r = Math.max(0, Math.min(radius, W / 2, H / 2));
  const key = `${W}x${H}r${r.toFixed(1)}b${band}s${strength}`;
  const cached = mapCache.get(key);
  if (cached) return cached;

  const cx = (W - 1) / 2;
  const cy = (H - 1) / 2;
  const hw = W / 2 - r;
  const hh = H / 2 - r;
  // SDF скруглённого прямоугольника: <0 снаружи, >0 внутри
  const sd = (x: number, y: number) => {
    const qx = Math.abs(x - cx) - hw;
    const qy = Math.abs(y - cy) - hh;
    const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
    return Math.min(Math.max(qx, qy), 0) + outside - r;
  };

  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";
  const img = ctx.createImageData(W, H);
  const enc = 127 / SCALE;

  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const i = (y * W + x) * 4;
      const n = -sd(x, y); // расстояние внутрь от кромки
      if (n <= 0) {
        // Снаружи фигуры — нейтральная карта, без сдвига и без кольца
        img.data[i] = 128;
        img.data[i + 1] = 128;
        img.data[i + 2] = 0;
        img.data[i + 3] = 255;
        continue;
      }
      const t = Math.max(0, Math.min(1, 1 - n / band));
      // Дуга вместо smoothstep: резкое сжатие у самой кромки
      const height = Math.sqrt(1 - (1 - t) * (1 - t));
      const mag = height * strength;
      // Градиент SDF численно: указывает наружу, для выборки нужен внутрь
      const dx = (sd(x + 1, y) - sd(x - 1, y)) / 2;
      const dy = (sd(x, y + 1) - sd(x, y - 1)) / 2;
      const len = Math.hypot(dx, dy) || 1;
      img.data[i] = 128 + (-dx / len) * mag * enc;
      img.data[i + 1] = 128 + (-dy / len) * mag * enc;
      img.data[i + 2] = t * 255; // кольцо кромки → блик через feColorMatrix
      img.data[i + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  const url = canvas.toDataURL();
  mapCache.set(key, url);
  return url;
}

const lensSupported = () =>
  typeof CSS !== "undefined" && CSS.supports("backdrop-filter", "url(#x)");

export function LiquidGlass({
  children,
  className,
  as = "div",
  role,
  strength = 36,
  band = 22,
}: Props) {
  const Tag = as;
  const ref = useRef<HTMLElement | null>(null);
  const filterId = `lg${useId().replace(/[^a-zA-Z0-9-]/g, "")}`;
  const [lens, setLens] = useState<{
    href: string;
    w: number;
    h: number;
  } | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !lensSupported()) return;
    let frame = 0;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const radius = parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
      const href = buildMap(rect.width, rect.height, radius, band, strength);
      if (href) setLens({ href, w: rect.width, h: rect.height });
    };
    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    };
    schedule();
    const ro = new ResizeObserver(schedule);
    ro.observe(el);
    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
    };
  }, [band, strength]);

  return (
    <>
      <Tag
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        ref={ref as any}
        className={lens ? `${className ?? ""} glass-lens` : className}
        role={role}
        style={lens ? { backdropFilter: `url(#${filterId})` } : undefined}
      >
        {children}
      </Tag>
      {lens && (
        <svg
          aria-hidden
          width="0"
          height="0"
          style={{ position: "absolute" }}
        >
          <filter
            id={filterId}
            x="-10%"
            y="-10%"
            width="120%"
            height="120%"
            colorInterpolationFilters="sRGB"
          >
            <feImage
              href={lens.href}
              x="0"
              y="0"
              width={lens.w}
              height={lens.h}
              preserveAspectRatio="none"
              result="map"
            />
            <feDisplacementMap
              in="SourceGraphic"
              in2="map"
              scale={SCALE}
              xChannelSelector="R"
              yChannelSelector="G"
              result="disp"
            />
            {/* стекло пропускает фон чуть размытым и насыщенным */}
            <feColorMatrix in="disp" type="saturate" values="1.25" result="sat" />
            <feGaussianBlur in="sat" stdDeviation="1.5" result="soft" />
            {/* кольцо кромки из B-канала карты → полупрозрачный белый блик */}
            <feColorMatrix
              in="map"
              type="matrix"
              values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 1.6 -0.55 0"
              result="rimA"
            />
            <feFlood floodColor="#ffffff" floodOpacity="0.6" result="wf" />
            <feComposite in="wf" in2="rimA" operator="in" result="rim" />
            <feMerge>
              <feMergeNode in="soft" />
              <feMergeNode in="rim" />
            </feMerge>
          </filter>
        </svg>
      )}
    </>
  );
}
