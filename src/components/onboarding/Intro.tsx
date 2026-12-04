"use client";

// Вступление первого визита: знак-пин падает на место, слово «Pinly»
// собирается из букв, справа поднимается стена пинов. Показывается один
// раз на устройстве (флаги — src/lib/onboarding.ts) и заново после
// регистрации.
//
// Экран не закрывается сам: он ждёт человека — кнопку «Начать сохранять»,
// «Пропустить» или Esc. Авто-таймера нет намеренно: анимация должна
// доиграть и дать прочитать фразу, а не исчезнуть под рукой.
//
// Стена реагирует на курсор лёгким параллаксом (только там, где есть
// точный указатель и не просили «меньше движения»).

import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { LogoMark } from "@/components/ui/LogoMark";

type Pin = { h: number; tone: number };

const RATIOS = [0.7, 0.9, 1.1, 1.35, 1.55];
const BASE = 148;

// Детерминированный ГПСЧ: сервер и клиент рисуют одну и ту же стену, иначе
// гидрация ловит разные style у карточек.
function seeded(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function makeColumns(count = 6): Pin[][] {
  const rnd = seeded(11);
  return Array.from({ length: count }, (_, c) => {
    const pins: Pin[] = [];
    const length = 12 + (c % 3);
    for (let i = 0; i < length; i++) {
      pins.push({
        h: Math.round(BASE * RATIOS[Math.floor(rnd() * RATIOS.length)]),
        tone: 1 + Math.floor(rnd() * 10),
      });
    }
    return pins;
  });
}

const WORD = "Pinly";

// Фокус уводим на кнопку, когда буквы уже встали: до этого её ещё нет на
// экране, и прыжок фокуса выглядел бы как мигание.
const FOCUS_DELAY_MS = 1900;

export function Intro({ onDone }: { onDone: () => void }) {
  const [columns] = useState(() => makeColumns());
  const [closing, setClosing] = useState(false);
  const doneRef = useRef(false);
  const onDoneRef = useRef(onDone);
  const startRef = useRef<HTMLButtonElement>(null);
  const wallRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    onDoneRef.current = onDone;
  }, [onDone]);

  const close = useCallback(() => {
    if (doneRef.current) return;
    doneRef.current = true;
    setClosing(true);
    // даём кадру доиграть фейд (см. .intro-closing в globals.css), затем
    // снимаем слой
    window.setTimeout(() => onDoneRef.current(), 240);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.intro = "on";
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const focusTimer = window.setTimeout(
      () => startRef.current?.focus({ preventScroll: true }),
      reduced ? 0 : FOCUS_DELAY_MS,
    );
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(focusTimer);
      document.removeEventListener("keydown", onKey);
      delete root.dataset.intro;
    };
  }, [close]);

  // Параллакс стены: смещение в пределах десятка пикселей, поэтому это
  // глубина, а не карусель. Слушаем окно, а не сам слой, — курсор может
  // быть где угодно, включая левую половину с текстом.
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    const wall = wallRef.current;
    if (!wall) return;
    let frame = 0;
    let lastX = 0;
    let lastY = 0;
    const apply = () => {
      frame = 0;
      wall.style.setProperty("--px", `${(lastX * -26).toFixed(2)}px`);
      wall.style.setProperty("--py", `${(lastY * -18).toFixed(2)}px`);
    };
    const onMove = (e: PointerEvent) => {
      lastX = e.clientX / window.innerWidth - 0.5;
      lastY = e.clientY / window.innerHeight - 0.5;
      if (frame) return;
      frame = window.requestAnimationFrame(apply);
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <div
      className={`intro${closing ? " intro-closing" : ""}`}
      role="dialog"
      aria-modal="true"
      aria-labelledby="intro-title"
      aria-describedby="intro-tag"
    >
      <section className="intro-hero">
        <button type="button" className="intro-skip" onClick={close}>
          Пропустить
        </button>
        <span className="intro-badge">
          <LogoMark className="intro-logo" priority />
        </span>
        <h2 id="intro-title" className="intro-word">
          {WORD.split("").map((letter, i) => (
            <span
              key={i}
              className="intro-letter"
              style={{ "--i": i } as CSSProperties}
            >
              {letter}
            </span>
          ))}
        </h2>
        <p id="intro-tag" className="intro-tag">
          Визуальная лента идей: интерьер, рецепты, путешествия и многое
          другое. Сохраняйте понравившееся на доски.
        </p>
        <div className="intro-actions">
          <button ref={startRef} type="button" className="intro-start" onClick={close}>
            Начать сохранять
          </button>
        </div>
      </section>

      <div className="intro-wall" ref={wallRef} aria-hidden="true">
        {columns.map((pins, c) => (
          <div
            key={c}
            className="intro-col"
            style={{ "--i": c } as CSSProperties}
          >
            <div
              className={`intro-track${c % 2 ? " intro-track-reverse" : ""}`}
              style={{ "--dur": `${34 + (c % 3) * 6}s` } as CSSProperties}
            >
              {pins.concat(pins).map((pin, i) => (
                <span
                  key={i}
                  className="intro-pin"
                  style={{
                    height: `${pin.h}px`,
                    "--tone": `var(--pin-tone-${pin.tone})`,
                  } as CSSProperties}
                />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
