"use client";

// «Сохранить по ссылке»: поле для адреса страницы и вызов POST
// /api/pins/from-url. Сервер читает страницу сам; здесь только валидация
// ввода, состояния ожидания и понятные русские ошибки.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CATEGORIES } from "@/data/mock-pins";
import { saveFromUrl } from "@/lib/api/pins";
import { ApiError } from "@/lib/api/http";
import { useUser } from "@/lib/state/session";

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const detail = err.serverMessage;
    if (detail === "nopin") return "Страница запрещает сохранять свои изображения (nopin).";
    if (detail === "no image") return "На странице не нашлось картинки для превью.";
    if (detail === "image host not allowed" || detail === "host not allowed") {
      return "Хостинг этой картинки не входит в разрешённый список.";
    }
    if (detail && detail.includes("отклонён")) return detail;
    if (err.status === 413) return "Страница или картинка слишком большая.";
    if (err.status === 401) return "Войдите, чтобы сохранять пины.";
    if (err.status === 429) return "Слишком много попыток — подождите немного.";
    if (err.status === 502 || err.status === 504) return "Сайт не ответил или картинка недоступна.";
    if (err.status === 422) return "Не удалось прочитать страницу: проверьте ссылку и доступность сайта.";
  }
  return "Не удалось сохранить по ссылке. Попробуйте ещё раз.";
}

export function SaveFromUrlDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [category, setCategory] = useState(CATEGORIES[0] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicateId, setDuplicateId] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, busy, onClose]);

  if (!open) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const raw = url.trim();
    if (!raw) {
      setError("Вставьте ссылку на страницу с картинкой.");
      return;
    }
    const pageUrl = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
    if (!/^https:\/\//i.test(pageUrl)) {
      setError("Нужна ссылка, начинающаяся с https://.");
      return;
    }
    setBusy(true);
    setError(null);
    setDuplicateId(null);
    try {
      const result = await saveFromUrl({ pageUrl, category });
      if (result.duplicate) {
        setBusy(false);
        setDuplicateId(result.pin.id);
        setError("Этот пин уже сохранён — копия не создана.");
        return;
      }
      onClose();
      router.push(`/pin/${result.pin.id}`);
      router.refresh();
    } catch (err) {
      setBusy(false);
      setError(errorMessage(err));
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] grid place-items-center bg-[var(--scrim)] p-4"
      onClick={() => !busy && onClose()}
    >
      <form
        role="dialog"
        aria-modal="true"
        aria-labelledby="save-url-title"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-3xl bg-surface-card p-6 shadow-xl"
      >
        <h2 id="save-url-title" className="text-lg font-bold">
          Сохранить по ссылке
        </h2>
        <p className="mt-2 text-sm text-muted">
          Вставьте ссылку на страницу: сервер сам найдёт картинку, название и
          источник. Если страница запрещает сохранение, мы её не возьмём.
        </p>
        <div className="mt-4">
          <label htmlFor="save-url-input" className="mb-1.5 block text-sm font-semibold">
            Ссылка на страницу
          </label>
          <input
            id="save-url-input"
            type="url"
            inputMode="url"
            autoComplete="url"
            required
            autoFocus
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://…"
            className="w-full rounded-2xl bg-surface px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-accent/40"
          />
        </div>
        <label className="mt-4 block text-sm font-semibold">
          Категория
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="mt-1.5 w-full rounded-2xl bg-surface px-4 py-3 text-sm font-normal text-foreground outline-none focus:ring-2 focus:ring-accent/40"
          >
            {CATEGORIES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        {error && (
          <p role="alert" className="mt-3 text-sm text-danger">
            {error}
          </p>
        )}
        {duplicateId && (
          <Link
            href={`/pin/${duplicateId}`}
            onClick={onClose}
            className="mt-2 inline-flex min-h-11 items-center text-sm font-semibold underline underline-offset-2"
          >
            Открыть сохранённый пин
          </Link>
        )}
        <div className="mt-6 flex gap-2">
          <button
            type="submit"
            disabled={busy}
            className="min-h-11 flex-1 rounded-full bg-foreground px-4 text-sm font-semibold text-background transition-transform duration-150 ease-pop hover:brightness-110 active:scale-[0.98] disabled:opacity-50"
          >
            {busy ? "Читаем страницу…" : "Сохранить"}
          </button>
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="min-h-11 rounded-full px-5 text-sm font-semibold text-muted hover:bg-surface-hover hover:text-foreground active:scale-[0.98] disabled:opacity-50"
          >
            Отмена
          </button>
        </div>
      </form>
    </div>
  );
}

/** Кнопка для пустой ленты: показывается только вошедшему пользователю. */
export function SaveFromUrlButton({ className }: { className?: string }) {
  const { user, ready, enabled } = useUser();
  const [open, setOpen] = useState(false);
  if (!ready || !enabled || !user) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className={className}>
        Сохранить по ссылке
      </button>
      {open && <SaveFromUrlDialog open onClose={() => setOpen(false)} />}
    </>
  );
}
