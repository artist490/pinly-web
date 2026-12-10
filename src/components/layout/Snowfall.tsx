"use client";

// Снег поверх страницы в новогодний сезон (1 декабря — 12 января).
//
// Слой декоративный и полностью неинтерактивный: aria-hidden, pointer-events:
// none. Это не мелочь — карточки ленты должны оставаться кликабельными,
// а экранный диктор не должен объявлять двадцать снежинок.
//
// Форма — SVG-снежинка, а не кружок: на светлой теме белые точки на белом
// фоне не видны, а серые читаются как грязь на экране.
//
// Настроен на «едва заметно»: 12 частиц, медленное падение (16–28 с),
// прозрачность 0.18–0.42. Первая версия была 24 штуки, крупные и частые —
// на ленте это отвлекало от просмотра работ, а снег здесь фон, не событие.
// Движение на периферии зрения замечается даже при низкой прозрачности,
// поэтому экономить нужно именно количество и скорость, а не только альфу.
//
// Производительность: анимируются только transform и opacity (композитор
// не пересчитывает layout).

import { useEffect, useState, type CSSProperties } from "react";
import { IconSnowflake } from "@/components/ui/Icons";

type Flake = {
  /** Позиция по горизонтали, % ширины экрана */
  left: number;
  /** Размер, px */
  size: number;
  /** Задержка старта, чтобы снег шёл волной, а не строем */
  delay: number;
  /** Длительность падения, с */
  duration: number;
  /** Смещение по горизонтали за время падения, px — «ветер» */
  drift: number;
  /** Прозрачность: часть снежинок едва видна, это даёт глубину */
  opacity: number;
  /** Медленное вращение вокруг своей оси, градусы */
  spin: number;
};

const COUNT = 12;

function makeFlakes(): Flake[] {
  return Array.from({ length: COUNT }, () => ({
    left: Math.random() * 100,
    size: 8 + Math.random() * 7,
    delay: Math.random() * 14,
    duration: 16 + Math.random() * 12,
    drift: Math.random() * 60 - 30,
    opacity: 0.18 + Math.random() * 0.24,
    spin: (Math.random() > 0.5 ? 1 : -1) * (120 + Math.random() * 240),
  }));
}

export function Snowfall({ active }: { active: boolean }) {
  // Частицы создаются в эффекте, а не в ленивом инициализаторе: Next 16
  // пререндерит клиентские компоненты на сервере и падает на Math.random()
  // («encountered the unstable value Math.random()»). setState внутри
  // setTimeout, а не синхронно в теле эффекта — иначе линтер справедливо
  // ругается на каскадный рендер.
  const [flakes, setFlakes] = useState<Flake[] | null>(null);

  useEffect(() => {
    if (!active) return;
    const id = window.setTimeout(() => setFlakes(makeFlakes()), 0);
    return () => window.clearTimeout(id);
  }, [active]);

  if (!active || !flakes) return null;

  return (
    <div className="snowfall" aria-hidden="true">
      {flakes.map((f, i) => (
        <span
          key={i}
          className="snow-flake"
          style={
            {
              "--left": `${f.left}%`,
              "--size": `${f.size}px`,
              "--delay": `${f.delay}s`,
              "--duration": `${f.duration}s`,
              "--drift": `${f.drift}px`,
              "--opacity": f.opacity,
              "--spin": `${f.spin}deg`,
            } as CSSProperties
          }
        >
          <IconSnowflake size={f.size} className="snow-icon" />
        </span>
      ))}
    </div>
  );
}
