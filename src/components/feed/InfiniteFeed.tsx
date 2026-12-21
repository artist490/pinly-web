"use client";

// Бесконечная лента: первая порция может прийти с сервера (SSR), дальше —
// догрузка по 20 пинов, когда сентинел попадает в зону видимости (600px).
//
// Три вещи, без которых лента «бесконечна» буквально:
// • сетевой сбой — не «конец ленты»: показываем ошибку и «Повторить»;
// • потолок в MAX_VISIBLE пинов с кнопкой «Показать ещё» — DOM и память
// не растут всю сессию;
// • AbortController — смена категории или уход со страницы обрывают запрос,
// а не оставляют его догружаться в никуда.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { Pin } from "@/lib/pin";
import { fetchFeedPage } from "@/lib/api/feed";
import { MasonryGrid } from "@/components/ui/MasonryGrid";
import { EmptyIllustration } from "@/components/ui/EmptyIllustration";
import { SaveFromUrlButton } from "@/components/pin/SaveFromUrlDialog";

const MAX_VISIBLE = 300;

export function InfiniteFeed({
  category,
  q,
  initialPins,
  initialCursor,
  empty,
  onCount,
}: {
  category?: string;
  /** Поисковый запрос: тот же /api/feed и тот же курсор, только выдача по q. */
  q?: string;
  initialPins?: Pin[];
  initialCursor?: number | null;
  /** Чем заменить «ничего нет», когда у выдачи свой текст. У поиска это
   *  «по запросу … ничего не нашлось», а не «источник молчит». */
  empty?: ReactNode;
  /** Сколько карточек сейчас показано. Состояние страниц живёт здесь, а
   *  счётчик — в заголовке родителя, поэтому он просит его вернуть. */
  onCount?: (shown: number) => void;
}) {
  const hasInitial = initialPins !== undefined;
  const [pins, setPins] = useState<Pin[]>(initialPins ?? []);
  const [cursor, setCursor] = useState<number | null>(hasInitial ? (initialCursor ?? null) : 0);
  const [loading, setLoading] = useState(!hasInitial);
  const [error, setError] = useState<string | null>(null);
  const [cap, setCap] = useState(MAX_VISIBLE);
  // Страница не дала новых карточек, но сервер обещает продолжение (внешний
  // источник временно недоступен) — не крутим запросы по кругу, ждём клик.
  const [stalled, setStalled] = useState(false);
  const sentinel = useRef<HTMLDivElement>(null);
  const busy = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const pinsRef = useRef<Pin[]>(pins);
  useEffect(() => {
    pinsRef.current = pins;
  }, [pins]);

  // История поиска: фиксируем факт запроса для авторизованного пользователя
  // (анонимам сервер отвечает 204 без записи). Один раз на запрос.
  const recordedQuery = useRef<string | null>(null);
  useEffect(() => {
    const query = q?.trim();
    if (!query || recordedQuery.current === query) return;
    recordedQuery.current = query;
    void fetch("/api/search/history", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ kind: "text", query, category: category ?? "" }),
      keepalive: true,
    }).catch(() => undefined);
  }, [q, category]);

  const loadMore = useCallback(
    async (cur: number) => {
      if (busy.current) return;
      busy.current = true;
      controller.current?.abort();
      const signal = (controller.current = new AbortController()).signal;
      try {
        const page = await fetchFeedPage({ category, q, cursor: cur, signal });
        // Разные запросы Openverse могут вернуть одну картинку — дубли на
        // стыке страниц убираем. Пустая порция при живом курсоре — это
        // «источник не ответил», а не «лента кончилась»: помечаем остановку,
        // чтобы наблюдатель не слал запросы без остановки.
        const prev = pinsRef.current;
        const seen = new Set(cur === 0 ? [] : prev.map((p) => p.id));
        const fresh = cur === 0 ? page.pins : page.pins.filter((p) => !seen.has(p.id));
        const nextPins = cur === 0 ? page.pins : fresh.length > 0 ? [...prev, ...fresh] : prev;
        pinsRef.current = nextPins;
        setPins(nextPins);
        setCursor(page.nextCursor);
        setStalled(fresh.length === 0 && page.nextCursor !== null);
        setError(null);
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setError("Лента не догрузилась — проверьте соединение или бэкенд.");
        }
      } finally {
        setLoading(false);
        busy.current = false;
      }
    },
    [category, q],
  );

  useEffect(
    () => () => {
      controller.current?.abort();
    },
    [],
  );

  // Счётчик для заголовка родителя: stable setState из useState, поэтому
  // эффект не заводит цикл.
  useEffect(() => {
    onCount?.(pins.length);
  }, [onCount, pins.length]);

  // Начальная загрузка — тот же наблюдатель: без серверной порции сентинел
  // виден сразу, поэтому первая страница приходит в первом же проходе.
  useEffect(() => {
    const el = sentinel.current;
    if (!el || cursor === null || pins.length >= cap || stalled) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries[0].isIntersecting) return;
        setLoading(true);
        loadMore(cursor);
      },
      { rootMargin: "1200px 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [cursor, loadMore, pins.length, cap, stalled]);

  const retry = () => {
    // При пустой первой порции курсор null («страниц больше нет»), но начинать
    // надо с нуля — иначе «Повторить» была бы мёртвой кнопкой.
    const cur = cursor ?? 0;
    setLoading(true);
    loadMore(cur);
  };

  const reachedCap = pins.length >= cap && cursor !== null;
  // Пустая выдача без ошибки и без загрузки, и курсор говорит «страниц больше
  // нет» = источник отдал ноль пинов. Без этой ветки человек видел белый экран
  // и ни одного объяснения. Условие по cursor нужно, чтобы не мигать подсказкой
  // на пустой серверной порции, из которой лента ещё догрузится.
  const noResults = !loading && !error && pins.length === 0 && cursor === null;

  return (
    <div>
      {/* Без скелетонов: пока пинов нет (первая загрузка), — строка «Загрузка…»,
          карточки появляются только с готовыми картинками */}
      {pins.length > 0 && (
        <MasonryGrid pins={reachedCap ? pins.slice(0, cap) : pins} />
      )}
      <div ref={sentinel} className="h-2" />
      {loading && <p className="py-6 text-center text-sm text-muted">Загрузка…</p>}
      {error && (
        <div className="py-6 text-center text-sm">
          <p className="text-danger" role="alert">{error}</p>
          <button
            type="button"
            onClick={retry}
            className="mt-3 rounded-full bg-foreground px-5 py-2 font-semibold text-background hover:opacity-90"
          >
            Повторить
          </button>
        </div>
      )}
      {noResults && (
        <div className="py-16 text-center">
          {empty ?? (
            <>
              <EmptyIllustration name="box" />
              <p className="mt-3 text-muted">
                Лента не заполнилась — источник картинок ничего не вернёт. Попробуйте
                ещё раз или зайдите позже.
              </p>
              <button
                type="button"
                onClick={retry}
                className="mt-4 rounded-full bg-foreground px-5 py-2 font-semibold text-background hover:opacity-90"
              >
                Повторить
              </button>
              <div className="mt-3">
                <SaveFromUrlButton className="min-h-11 rounded-full border border-border-soft px-5 py-2 text-sm font-semibold hover:bg-surface-hover" />
              </div>
            </>
          )}
        </div>
      )}
      {reachedCap && !loading && (
        <button
          type="button"
          onClick={() => setCap((c) => c + MAX_VISIBLE)}
          className="mx-auto mt-4 block rounded-full bg-surface px-6 py-3 text-sm font-semibold hover:bg-surface-card"
        >
          Показать ещё
        </button>
      )}
      {stalled && !reachedCap && !loading && !error && cursor !== null && (
        <button
          type="button"
          onClick={() => setStalled(false)}
          className="mx-auto mt-4 block rounded-full bg-surface px-6 py-3 text-sm font-semibold hover:bg-surface-card"
        >
          Показать ещё
        </button>
      )}
      {!loading && !error && !reachedCap && cursor === null && pins.length > 0 && (
        <p className="py-8 text-center text-sm text-muted">Это всё</p>
      )}
    </div>
  );
}
