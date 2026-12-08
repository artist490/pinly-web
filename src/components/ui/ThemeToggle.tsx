"use client";

// Переключатель темы: светлая → тёмная → системная. Выбор хранится в
// localStorage, по умолчанию — системная (решается инлайн-скриптом в layout
// до отрисовки).
//
// Источник правды — атрибут data-theme на <html>: его ставит скрипт до
// гидрации. Читаем его через useSyncExternalStore, поэтому расхождения
// сервер/клиент нет и setState в эффекте не нужен.

import { useEffect, useSyncExternalStore } from "react";
import { IconMoon, IconSun, IconMonitor } from "@/components/ui/Icons";

type Theme = "light" | "dark";
/** Что выбрал человек: системная тема — это отсутствие ключа в localStorage. */
type Mode = Theme | "system";

const KEY = "pinly:theme";
const QUERY = "(prefers-color-scheme: dark)";

const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function systemTheme(): Theme {
  return window.matchMedia(QUERY).matches ? "dark" : "light";
}

function getSnapshot(): Mode {
  try {
    const saved = window.localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // localStorage недоступен — считаем выбор системным
  }
  return "system";
}

// На сервере выбора нет — рендер начинается с системной.
function getServerSnapshot(): Mode {
  return "system";
}

function applyMode(mode: Mode): void {
  const effective: Theme = mode === "system" ? systemTheme() : mode;
  document.documentElement.dataset.theme = effective;
  try {
    if (mode === "system") window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, mode);
  } catch {
    // без персиста — просто до перезагрузки
  }
  for (const listener of listeners) listener();
}

// Совместимость: прежний API оставлял только «светлая/тёмная».
export function applyTheme(theme: Theme): void {
  applyMode(theme);
}

const NEXT: Record<Mode, Mode> = { light: "dark", dark: "system", system: "light" };

const LABEL: Record<Mode, string> = {
  light: "Светлая тема",
  dark: "Тёмная тема",
  system: "Системная тема",
};

export function ThemeToggle() {
  const mode = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  // В системном режиме смена темы ОС должна применяться сразу, без
  // перезагрузки: иначе «системная» остаётся на том, что было при загрузке.
  useEffect(() => {
    if (mode !== "system") return;
    const media = window.matchMedia(QUERY);
    const onChange = () => {
      document.documentElement.dataset.theme = media.matches ? "dark" : "light";
    };
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [mode]);

  return (
    <button
      type="button"
      onClick={() => applyMode(NEXT[mode])}
      aria-label={`${LABEL[mode]}. Нажмите, чтобы переключить`}
      title={LABEL[mode]}
      className="grid h-11 w-11 place-items-center rounded-full bg-surface text-foreground hover:bg-surface-hover"
    >
      {mode === "light" && <IconSun />}
      {mode === "dark" && <IconMoon />}
      {mode === "system" && <IconMonitor />}
    </button>
  );
}
