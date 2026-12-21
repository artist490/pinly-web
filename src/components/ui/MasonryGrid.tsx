"use client";

// Masonry как в Pinterest: карточка встаёт под самой короткой колонкой.
//
// Раскладку считает не браузер и не ResizeObserver, а сама сетка — по
// пропорциям пинов (width/height приходят с сервера). Получается CSS grid
// с мелкими строками, высота строки привязана к ширине колонки, а каждой
// карточке заданы колонка, строка и высота в строках. Позиции зависят
// только от списка пинов, поэтому:
// • сервер и клиент считают одинаково — гидратация без скачка;
// • догрузка ничего не двигает: новые карточки продолжают заполнять низ.
//
// Раньше были CSS-колонки с column-fill: balance — браузер заново распределял
// все карточки при каждой догрузке, и показанные перелетали по ленте.
//
// Число колонок меняется по ширине экрана (2 → 5), поэтому позиция считается
// для каждого варианта, а медиазапросы в globals.css (.masonry-*) выбирают
// нужную. Геометрия — правила там, схема — здесь.

import { memo, useCallback, useState, type CSSProperties } from "react";
import type { Pin } from "@/lib/pin";
import { PinCard } from "@/components/feed/PinCard";
import { pinImageSize } from "@/lib/pin";

// Сколько первых карточек грузить без lazy. «Первые» — по порядку в DOM,
// сверху вниз первой колонки, затем второй; вверху экрана оказываются
// первые ~N по числу колонок. Берём с запасом — 5 колонок × ~2 ряда.
const ABOVE_THE_FOLD = 4;

// Строк на одну ширину колонки: строка = ширина колонки / ROWS_PER_WIDTH.
// Высота рамки картинки округляется вверх до целых строк (лишнее срезается
// cover'ом), поэтому чем мельче строка, тем точнее пропорции. Но Firefox не
// размещает элементы дальше 10 000-й строки сетки: при 20 строках лента из
// 600 пинов на телефоне занимает около 8 500 строк.
const ROWS_PER_WIDTH = 20;

// Отступ между карточками — целое число строк, поэтому на широких колонках
// он больше. Число строк для каждого варианта числа колонок.
const GAP_ROWS: Record<number, number> = { 2: 2, 3: 1, 4: 1, 5: 1 };

/** Колонка, строка и высота (в строках) каждой карточки — для всех вариантов числа колонок. */
function place(pins: Pin[]) {
  const variants = [2, 3, 4, 5].map((columns) => {
    const bottoms = new Array<number>(columns).fill(0);
    return pins.map((pin) => {
      const [w, h] = pinImageSize(pin);
      const imageRows = Math.ceil((h / w) * ROWS_PER_WIDTH);
      let column = 0;
      for (let c = 1; c < columns; c++) if (bottoms[c] < bottoms[column]) column = c;
      const row = bottoms[column];
      bottoms[column] += imageRows + GAP_ROWS[columns];
      return { column: column + 1, row: row + 1, rows: imageRows + GAP_ROWS[columns] };
    });
  });
  return pins.map((pin, i) => {
    const [w, h] = pinImageSize(pin);
    const style: Record<string, number | string> = {
      // высота рамки картинки в строках — одна для любого числа колонок
      "--h": Math.ceil((h / w) * ROWS_PER_WIDTH),
    };
    variants.forEach((positions, v) => {
      const n = v + 2;
      style[`--c${n}`] = positions[i].column;
      style[`--r${n}`] = positions[i].row;
      style[`--s${n}`] = positions[i].rows;
    });
    return style as CSSProperties;
  });
}

export const MasonryGrid = memo(function MasonryGrid({
  pins,
  variant = "feed",
}: {
  pins: Pin[];
  // related — подборка к одной работе: до четырёх колонок вместо пяти.
  variant?: "feed" | "related";
}) {
  // Карточки, которые не смогли показать картинку (или их скрыли кнопкой
  // «Меньше такого»). Иначе ячейка остаётся в сетке пустой и оставляет дыру:
  // Masonry пересчитывает раскладку без них, и остальные сдвигаются на место.
  const [dead, setDead] = useState<ReadonlySet<string>>(() => new Set());
  const bury = useCallback((id: string) => {
    setDead((prev) => {
      if (prev.has(id)) return prev;
      const next = new Set(prev);
      next.add(id);
      return next;
    });
  }, []);
  const live = dead.size > 0 ? pins.filter((pin) => !dead.has(pin.id)) : pins;
  const positions = place(live);
  return (
    <div className={`masonry${variant === "related" ? " masonry--max4" : ""}`}>
      <div className="masonry-grid">
        {live.map((pin, i) => (
          <div key={pin.id} className="masonry-item" style={positions[i]}>
            <PinCard pin={pin} priority={i < ABOVE_THE_FOLD} onDead={bury} />
          </div>
        ))}
      </div>
    </div>
  );
});
