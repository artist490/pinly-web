"use client";

// Переключатель темы: светлая ↔ тёмная. Выбор хранится в localStorage,
// по умолчанию — системная (решается инлайн-скриптом в layout до отрисовки).
//
// Источник правды — атрибут data-theme на <html>: его ставит скрипт до
// гидрации. Читаем его через useSyncExternalStore, поэтому расхождения
// сервер/клиент нет иsetState в эффекте не нужен.

import { useSyncExternalStore } from "react";
import { IconMoon, IconSun } from "@/components/ui/Icons";

type Theme = "light" | "dark";

const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function getSnapshot(): Theme {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

// На сервере темы нет — рендер начинается со светлой, как и скрипт по умолчанию.
function getServerSnapshot(): Theme {
  return "light";
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    window.localStorage.setItem("pinly:theme", theme);
  } catch {
    // без персиста — просто до перезагрузки
  }
  for (const listener of listeners) listener();
}

export function ThemeToggle() {
  const theme = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  return (
    <button
      type="button"
      onClick={() => applyTheme(theme === "dark" ? "light" : "dark")}
      aria-label={theme === "dark" ? "Светлая тема" : "Тёмная тема"}
      className="grid h-11 w-11 place-items-center rounded-full bg-surface text-foreground hover:bg-surface-hover"
    >
      {theme === "dark" ? <IconSun /> : <IconMoon />}
    </button>
  );
}
