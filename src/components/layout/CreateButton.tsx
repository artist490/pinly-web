"use client";

// Кнопка «создать пин» — только для вошедших. Меню из двух путей:
// загрузка файла и «Сохранить по ссылке» (сервер сам читает страницу).

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { IconPlus } from "@/components/ui/Icons";
import { SaveFromUrlDialog } from "@/components/pin/SaveFromUrlDialog";
import { useUser } from "@/lib/state/session";

export function CreateButton() {
  const { user, ready, enabled } = useUser();
  const [open, setOpen] = useState(false);
  const [urlOpen, setUrlOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("click", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!ready || !enabled || !user) return null;

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label="Создать пин"
        aria-haspopup="menu"
        aria-expanded={open}
        className="grid h-11 w-11 place-items-center rounded-full lg-cta"
      >
        <IconPlus size={18} />
      </button>
      {open && (
        <div
          role="menu"
          className="glass-panel animate-pop absolute right-0 top-12 z-50 w-56 rounded-2xl p-2"
        >
          <Link
            href="/pin/new"
            role="menuitem"
            onClick={() => setOpen(false)}
            className="flex min-h-11 items-center rounded-xl px-3 text-sm hover:bg-surface"
          >
            Загрузить файл
          </Link>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              setUrlOpen(true);
            }}
            className="flex min-h-11 w-full items-center rounded-xl px-3 text-left text-sm hover:bg-surface"
          >
            Сохранить по ссылке
          </button>
        </div>
      )}
      {urlOpen && <SaveFromUrlDialog open onClose={() => setUrlOpen(false)} />}
    </div>
  );
}
