"use client";

// Черновик формы нового пина: текст, категория и теги переживают закрытие
// вкладки. Файлы не сохраняем — blob-URL не переживает перезагрузку, а
// хранить сами байты в localStorage нельзя (лимит ~5 МБ на весь origin).
//
// Запись с задержкой: поле ввода не должно трогать localStorage на каждое
// нажатие. Восстановление — один раз при монтировании, чтобы возврат из
// медиатеки не затирал то, что человек уже поправил.

import { useCallback, useEffect, useRef } from "react";
import { readJson, removeKey, writeJson } from "@/lib/storage";

const KEY = "pinly:pin-draft:v1";
const SAVE_DELAY_MS = 400;

export type PinDraft = {
  title: string;
  description: string;
  category: string;
  tags: string;
};

export function readDraft(): PinDraft | null {
  const raw = readJson<Partial<PinDraft> | null>(KEY, null);
  if (!raw) return null;
  const draft: PinDraft = {
    title: typeof raw.title === "string" ? raw.title : "",
    description: typeof raw.description === "string" ? raw.description : "",
    category: typeof raw.category === "string" ? raw.category : "",
    tags: typeof raw.tags === "string" ? raw.tags : "",
  };
  // Пустой черновик не возвращаем: иначе «Восстановить?» всплывал бы
  // после любой случайной загрузки страницы.
  return draft.title || draft.description || draft.tags ? draft : null;
}

export function clearDraft(): void {
  removeKey(KEY);
}

/**
 * Сохраняет черновик с задержкой. Возвращает функцию немедленной записи —
 * её зовут перед публикацией, чтобы не потерять последние правки.
 */
export function usePinDraft(draft: PinDraft, enabled: boolean): () => void {
  const timer = useRef<number | null>(null);
  const latest = useRef(draft);

  // Синхронизация ref — в эффекте, а не в теле рендера: запись в ref во время
  // рендера React считает побочным эффектом (и StrictMode выполнит её дважды).
  useEffect(() => {
    latest.current = draft;
  }, [draft]);

  const flush = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
    if (!enabled) return;
    const value = latest.current;
    if (value.title || value.description || value.tags) writeJson(KEY, value);
    else removeKey(KEY);
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      timer.current = null;
      const value = latest.current;
      if (value.title || value.description || value.tags) writeJson(KEY, value);
      else removeKey(KEY);
    }, SAVE_DELAY_MS);
    return () => {
      if (timer.current !== null) {
        window.clearTimeout(timer.current);
        timer.current = null;
      }
    };
  }, [draft, enabled]);

  return flush;
}
