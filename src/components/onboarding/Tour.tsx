"use client";

// Пошаговые подсказки поверх интерфейса: подсвечивают реальную кнопку или
// поле и объясняют, что оно делает. Шаги строятся по странице и по тому,
// что вообще видно (гостю нет «Создать», на мобильном навигация снизу),
// поэтому один и тот же тур работает и на телефоне, и на десктопе.
// Флаг tourDone — в localStorage, после регистрации он сброшен.

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { markTourDone } from "@/lib/onboarding";

type Step = { selectors: string[]; title: string; body: string };
type Spot = { top: number; left: number; width: number; height: number };
type CardPos = { top: number; left: number; width: number; caret: number; below: boolean };

const SEARCH: Step = {
  selectors: ['input[aria-label="Поиск пинов"]', 'a[aria-label="Поиск пинов"]'],
  title: "Ищите словами или фото",
  body: "«Кухня», «рецепт», «море» — или значок камеры, если идея есть только на картинке.",
};

const FEED: Step = {
  selectors: ['main a[href^="/pin/"]'],
  title: "Лента идей",
  body: "Клик по карточке открывает пин: описание, похожее рядом и комментарии.",
};

const CREATE: Step = {
  selectors: ['a[aria-label="Создать пин"]', 'button[aria-label="Создать пин"]'],
  title: "Свой пин",
  body: "Кнопка «плюс» открывает загрузку файла или сохранение по ссылке.",
};

const BOARDS: Step = {
  selectors: ['header a[href="/boards"]', 'nav a[href="/boards"]'],
  title: "Доски",
  body: "Сохраняйте пины на доски — получится подборка для себя или для заказчика.",
};

const GROUPS: Step = {
  selectors: ['header a[href="/groups"]', 'nav a[href="/groups"]'],
  title: "Группы",
  body: "Общие темы и люди: вступайте, читайте ленту группы и публикуйте своё.",
};

const USER: Step = {
  selectors: ['button[aria-label="Меню пользователя"]', 'header a[href="/login"]'],
  title: "Меню",
  body: "Профиль, доски, сообщения, медиатека и настройки — здесь. Гостю — вход.",
};

const NEW_BOARD: Step = {
  selectors: ['input[placeholder*="Название новой доски"]'],
  title: "Первая доска",
  body: "Введите название и нажмите «Создать». Галочка «Секретная» скроет доску из ленты.",
};

// Лента есть на главной, в категориях, тегах, поиске и подписках; на досках
// и в чате сетки пинов нет — шаг про карточку там не нужен.
function isFeedPath(path: string) {
  return (
    path === "/" ||
    path.startsWith("/category/") ||
    path.startsWith("/tag/") ||
    path === "/search" ||
    path === "/subscriptions"
  );
}

function firstVisible(selectors: string[]): HTMLElement | null {
  for (const selector of selectors) {
    for (const el of Array.from(document.querySelectorAll<HTMLElement>(selector))) {
      if (el.closest('[aria-hidden="true"]')) continue;
      const rect = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      if (
        rect.width >= 8 &&
        rect.height >= 8 &&
        style.visibility !== "hidden" &&
        style.display !== "none"
      ) {
        return el;
      }
    }
  }
  return null;
}

function buildSteps(): Step[] {
  const path = window.location.pathname;
  const candidates =
    path === "/boards"
      ? [SEARCH, NEW_BOARD, BOARDS, GROUPS, USER]
      : [
          SEARCH,
          ...(isFeedPath(path) ? [FEED] : []),
          CREATE,
          BOARDS,
          GROUPS,
          USER,
        ];
  // цель могла не отрендериться (гость, узкий экран) — такой шаг не
  // показываем вовсе, чтобы подсказка не висела в пустоте
  return candidates.filter((step) => firstVisible(step.selectors) !== null);
}

export function Tour({ onDone }: { onDone: () => void }) {
  // Tour монтируется только после гидрации (флаг в Onboarding), поэтому
  // window здесь безопасен; проверка — на случай неожиданного SSR.
  const [steps] = useState<Step[]>(() =>
    typeof window === "undefined" ? [] : buildSteps(),
  );
  const [index, setIndex] = useState(0);
  const [spot, setSpot] = useState<Spot | null>(null);
  const [card, setCard] = useState<CardPos | null>(null);
  const targetRef = useRef<HTMLElement | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const doneRef = useRef(false);
  const onDoneRef = useRef(onDone);

  useEffect(() => {
    onDoneRef.current = onDone;
  }, [onDone]);

  const finish = useCallback(() => {
    if (doneRef.current) return;
    doneRef.current = true;
    markTourDone();
    onDoneRef.current();
  }, []);

  const measure = useCallback(() => {
    const el = targetRef.current;
    const cardEl = cardRef.current;
    if (!el || !cardEl) return;
    const rect = el.getBoundingClientRect();
    const width = cardEl.offsetWidth || Math.min(340, window.innerWidth - 24);
    const height = cardEl.offsetHeight || 180;
    const margin = 12;
    const gap = 14;
    const below = rect.bottom + gap + height <= window.innerHeight - margin;
    const top = below ? rect.bottom + gap : Math.max(margin, rect.top - gap - height);
    const center = rect.left + rect.width / 2;
    const left = Math.max(
      margin,
      Math.min(center - width / 2, window.innerWidth - width - margin),
    );
    setSpot({
      top: rect.top - 6,
      left: rect.left - 6,
      width: rect.width + 12,
      height: rect.height + 12,
    });
    setCard({
      top,
      left,
      width,
      caret: Math.max(24, Math.min(width - 24, center - left)),
      below,
    });
  }, []);

  // Целей не нашлось (например, страница без шапки) — не мучаем человека.
  useEffect(() => {
    if (steps.length > 0) return;
    const timer = window.setTimeout(finish, 0);
    return () => window.clearTimeout(timer);
  }, [steps.length, finish]);

  // Текущий шаг: прокручиваем цель в поле зрения, позиционируем подсветку
  // и карточку, переводим фокус на «Далее». Всё — по реальному rect,
  // поэтому подсветка остаётся на кнопке при смене размера окна.
  useEffect(() => {
    if (steps.length === 0) return;
    const step = steps[index];
    if (!step) return;
    const el = firstVisible(step.selectors);
    targetRef.current = el;
    if (!el) {
      // экран успел смениться — закрываемся, а не висим в пустоте
      const timer = window.setTimeout(finish, 0);
      return () => window.clearTimeout(timer);
    }
    const rect = el.getBoundingClientRect();
    const visible = rect.top >= 8 && rect.bottom <= window.innerHeight - 8;
    if (!visible) {
      el.scrollIntoView({
        block: "center",
        inline: "nearest",
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "auto"
          : "smooth",
      });
    }
    const raf = requestAnimationFrame(measure);
    // плавная прокрутка доезжает не за кадр — пересчитываем ещё раз
    const timer = window.setTimeout(measure, 340);
    nextRef.current?.focus({ preventScroll: true });
    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
  }, [steps, index, measure, finish]);

  useEffect(() => {
    if (steps.length === 0) return;
    let raf = 0;
    const onMove = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(measure);
    };
    window.addEventListener("resize", onMove);
    document.addEventListener("scroll", onMove, { capture: true, passive: true });
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onMove);
      document.removeEventListener("scroll", onMove, { capture: true });
    };
  }, [steps.length, measure]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") finish();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [finish]);

  if (steps.length === 0) return null;
  const step = steps[index];
  if (!step) return null;
  const last = index === steps.length - 1;

  return (
    <>
      {spot && (
        <div
          className="tour-spotlight"
          aria-hidden="true"
          style={{
            top: spot.top,
            left: spot.left,
            width: spot.width,
            height: spot.height,
          }}
        />
      )}
      <p className="sr-only" role="status">
        Шаг {index + 1} из {steps.length}: {step.title}
      </p>
      <div
        ref={cardRef}
        role="dialog"
        aria-labelledby="tour-title"
        aria-describedby="tour-body"
        className={`tour-card${card && !card.below ? " tour-card-above" : " tour-card-below"}`}
        style={{
          top: card?.top ?? 12,
          left: card?.left ?? 12,
          width: card?.width ?? Math.min(340, window.innerWidth - 24),
          "--caret": `${card?.caret ?? 24}px`,
          opacity: card ? 1 : 0,
        } as CSSProperties}
      >
        <p className="tour-count">
          Шаг {index + 1} из {steps.length}
        </p>
        <h2 id="tour-title" className="tour-title">
          {step.title}
        </h2>
        <p id="tour-body" className="tour-body">
          {step.body}
        </p>
        <div className="tour-actions">
          <button type="button" className="tour-skip" onClick={finish}>
            Пропустить
          </button>
          <div className="tour-grow" />
          {index > 0 && (
            <button
              type="button"
              className="tour-back"
              onClick={() => setIndex((value) => Math.max(0, value - 1))}
            >
              Назад
            </button>
          )}
          <button
            ref={nextRef}
            type="button"
            className="tour-next"
            onClick={() => (last ? finish() : setIndex((value) => value + 1))}
          >
            {last ? "Готово" : "Далее"}
          </button>
        </div>
      </div>
    </>
  );
}
