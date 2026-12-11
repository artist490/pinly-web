"use client";

// Сезонное оформление в настройках: кнопка-снежинка вместо ползунка «Снег»
// из футера. Ползунок в футере читался как системная настройка браузера и
// мешал правовым ссылкам; оформление — это настройка сайта, её место здесь.
//
// Секция целиком принадлежит этому компоненту: вне новогоднего окна не
// рисуется ничего, включая пустую карточку.
//
// Состояние живёт в localStorage (pinly:season:off), поэтому выключается
// и на других вкладках без перезагрузки: слушаем событие storage и
// собственное — для случая, когда снег рисуется в другом дереве компонентов.

import { useEffect, useState } from "react";
import { Section } from "@/components/settings/Section";
import { IconSnowflake } from "@/components/ui/Icons";
import {
  SEASON_CHANGED_EVENT,
  SEASON_CHECK_MS,
  SEASON_OFF_KEY,
  inSeasonWindow,
  seasonMuted,
  setSeasonEnabled,
} from "@/lib/season";

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

export function SnowSettings() {
  // На сервере сезон и localStorage неизвестны — до гидрации не рисуем ничего,
  // иначе карточка мигала бы на каждой странице.
  const [mounted, setMounted] = useState(false);
  const [enabled, setEnabled] = useState(true);
  // Снег выключен на уровне ОС: анимация скрыта в CSS (см. .snowfall в
  // globals.css), и переключатель, который «включает» невидимый снег, врёт.
  const [reduced, setReduced] = useState(false);
  // Окно сезона — состояние, а не проверка в рендере: карточка должна
  // появиться 1 декабря и исчезнуть 12 января на открытой странице.
  const [inWindow, setInWindow] = useState(false);

  useEffect(() => {
    const motion = window.matchMedia(REDUCED_MOTION);
    const readMotion = () => setReduced(motion.matches);
    // Отдельным кадром: setState синхронно в эффекте даёт лишний каскадный
    // рендер (и запрещён линтером проекта).
    const id = window.setTimeout(() => {
      setMounted(true);
      sync();
      readMotion();
    }, 0);

    function sync() {
      setEnabled(!seasonMuted());
      setInWindow(inSeasonWindow());
    }
    // Начало и конец сезона — по минутной проверке, без перезагрузки.
    const tick = window.setInterval(sync, SEASON_CHECK_MS);
    // Другая вкладка выключила снег — подхватываем без перезагрузки.
    const onStorage = (e: StorageEvent) => {
      if (e.key === SEASON_OFF_KEY) sync();
    };
    // Настройка «уменьшить движение» меняется в ОС при открытой вкладке.
    motion.addEventListener("change", readMotion);
    window.addEventListener("storage", onStorage);
    window.addEventListener(SEASON_CHANGED_EVENT, sync);
    return () => {
      window.clearTimeout(id);
      window.clearInterval(tick);
      motion.removeEventListener("change", readMotion);
      window.removeEventListener("storage", onStorage);
      window.removeEventListener(SEASON_CHANGED_EVENT, sync);
    };
  }, []);

  // Вне сезонного окна настраивать нечего.
  if (!mounted || !inWindow) return null;

  return (
    <Section
      title="Оформление"
      description="Новогоднее оформление включается само с 1 декабря по 12 января."
    >
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold">Снег на сайте</p>
          <p className="text-xs text-muted">
            {reduced
              ? "Система просит уменьшить движение — снег не показывается."
              : enabled
                ? "Идёт по странице поверх содержимого."
                : "Выключен: страницы без анимации."}
          </p>
        </div>
        {/* Кнопка-снежинка: включённый снег — залитая акцентная, выключенный —
            контурная и приглушённая. Роль switch, а не checkbox: состояние
            читается как «снег вкл/выкл», а не как выбор из списка. */}
        <button
          type="button"
          role="switch"
          aria-checked={enabled}
          aria-label="Снег на сайте"
          disabled={reduced}
          onClick={() => setSeasonEnabled(!enabled)}
          className={`grid h-12 w-12 shrink-0 place-items-center rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
            enabled
              ? "border-transparent bg-accent-fill text-accent-on"
              : "border-border-soft bg-surface text-muted hover:bg-surface-hover hover:text-foreground"
          }`}
        >
          <IconSnowflake size={22} />
        </button>
      </div>
    </Section>
  );
}
