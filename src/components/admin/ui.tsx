"use client";

// Общие мелочи админки: карточки счётчиков, бейджи статусов, кнопки действий,
// поиск с пагинацией и форматирование чисел/дат. Один вид на все разделы —
// иначе каждая страница изобретала бы свою кнопку.

import { useEffect, useState, type ReactNode } from "react";
import { countLabel } from "@/lib/plural";
import { timeAgo } from "@/lib/time";

export function fmtNum(n: number): string {
  return n.toLocaleString("ru-RU");
}

export function fmtDate(ts: number | null): string {
  if (!ts) return "—";
  return new Date(ts).toLocaleDateString("ru-RU", { day: "numeric", month: "short", year: "numeric" });
}

export function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} ГБ`;
}

export function StatCard({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-2xl bg-surface-card px-4 py-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">{label}</p>
      <p className="mt-1 text-2xl font-extrabold">{typeof value === "number" ? fmtNum(value) : value}</p>
      {hint && <p className="mt-0.5 text-xs text-muted">{hint}</p>}
    </div>
  );
}

export function Badge({ children, tone = "muted" }: { children: ReactNode; tone?: "muted" | "danger" | "accent" }) {
  const cls =
    tone === "danger"
      ? "bg-danger text-white"
      : tone === "accent"
        ? "bg-accent-fill text-accent-on"
        : "bg-surface-hover text-muted";
  return <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${cls}`}>{children}</span>;
}

export function ActionButton({
  children,
  onClick,
  disabled,
  danger,
  primary,
}: {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
  primary?: boolean;
}) {
  const cls = danger
    ? "bg-danger text-white hover:opacity-90"
    : primary
      ? "bg-accent-fill text-accent-on hover:brightness-110"
      : "hover:bg-surface-hover";
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`min-h-11 rounded-full px-4 py-2 text-sm font-semibold disabled:opacity-40 ${cls}`}
    >
      {children}
    </button>
  );
}

export function SearchBar({
  value,
  onChange,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
}) {
  const [draft, setDraft] = useState(value);
  // Внешнее значение (сброс фильтра снаружи) принимаем без эффекта:
  // сравниваем с предыдущим пропсом прямо при рендере.
  const [prevValue, setPrevValue] = useState(value);
  if (value !== prevValue) {
    setPrevValue(value);
    setDraft(value);
  }
  useEffect(() => {
    const t = setTimeout(() => {
      if (draft !== value) onChange(draft);
    }, 350);
    return () => clearTimeout(t);
  }, [draft, value, onChange]);
  return (
    <input
      type="search"
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      placeholder={placeholder}
      aria-label={placeholder}
      className="min-h-11 w-full max-w-sm rounded-full bg-surface-card px-4 text-sm outline-none placeholder:text-muted focus:bg-surface-hover"
    />
  );
}

export function FilterChips<T extends string>({
  options,
  value,
  onChange,
}: {
  // readonly: страницы передают списки через `as const`, и требование
  // изменяемого массива ломало типизацию всех фильтров админки.
  options: readonly { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Фильтр">
      {options.map((opt) => (
        <button
          key={opt.value}
          type="button"
          onClick={() => onChange(opt.value)}
          aria-pressed={value === opt.value}
          className={
            value === opt.value
              ? "min-h-11 rounded-full bg-foreground px-4 text-sm font-semibold text-background"
              : "min-h-11 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover"
          }
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

export function Pager({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / limit));
  const current = Math.floor(offset / limit) + 1;
  if (pages <= 1) return null;
  return (
    <div className="mt-6 flex items-center gap-3">
      <button
        type="button"
        disabled={offset <= 0}
        onClick={() => onChange(Math.max(0, offset - limit))}
        className="min-h-11 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover disabled:opacity-40"
      >
        Назад
      </button>
      <span className="text-sm text-muted">
        Страница {current} из {pages} · {countLabel(total, "запись", "записи", "записей")}
      </span>
      <button
        type="button"
        disabled={offset + limit >= total}
        onClick={() => onChange(offset + limit)}
        className="min-h-11 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover disabled:opacity-40"
      >
        Вперёд
      </button>
    </div>
  );
}

export function EmptyState({ text }: { text: string }) {
  return <p className="mt-8 text-sm text-muted">{text}</p>;
}

export function ErrorBanner({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <p role="alert" className="mt-3 text-sm text-danger">
      {text}
    </p>
  );
}

export function relativeTime(ts: number | null): string {
  if (!ts) return "—";
  return timeAgo(ts);
}
