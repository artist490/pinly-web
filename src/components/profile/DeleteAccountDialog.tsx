"use client";

// Подтверждение удаления аккаунта паролем: угнанная кука не должна позволять
// стереть чужие данные. Ошибку показывает здесь же, чтобы диалог не закрывался
// и человек мог исправить пароль.

import { useCallback, useEffect, useState } from "react";
import { isStatus } from "@/lib/api/http";
import { Field } from "@/components/ui/Field";

export function DeleteAccountDialog({
  open,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  onCancel: () => void;
  /** Бросить ошибку — диалог покажет её и останется открытым. */
  onConfirm: (password: string) => Promise<void>;
}) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Закрытие всегда очищает поле: при повторном открытии не должен
  // оставаться чужой пароль, набранный в прошлый раз.
  const close = useCallback(() => {
    setPassword("");
    setError(null);
    setBusy(false);
    onCancel();
  }, [onCancel]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) close();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, busy, close]);

  if (!open) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!password) {
      setError("Введите пароль.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onConfirm(password);
    } catch (err) {
      setBusy(false);
      setError(
        isStatus(err, 400)
          ? "Неверный пароль."
          : "Не удалось удалить аккаунт. Попробуйте ещё раз.",
      );
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] grid place-items-center bg-[var(--scrim)] p-4"
      onClick={() => !busy && close()}
    >
      <form
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-title"
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-sm rounded-3xl bg-surface-card p-6 shadow-xl"
      >
        <h2 id="delete-title" className="text-lg font-bold">
          Удалить аккаунт?
        </h2>
        <p className="mt-2 text-sm text-muted">
          Доски, пины, лайки, подписки, комментарии и сообщения будут стёрты
          безвозвратно. Подтвердите паролем — это защита, если сессию увели.
        </p>
        <div className="mt-4">
          <Field
            label="Пароль"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={setPassword}
          />
        </div>
        {error && (
          <p role="alert" className="mt-3 text-sm text-danger">
            {error}
          </p>
        )}
        <div className="mt-6 flex gap-2">
          <button
            type="submit"
            disabled={busy}
            className="min-h-11 flex-1 rounded-full bg-danger px-4 text-sm font-semibold text-white transition-transform duration-150 ease-pop hover:brightness-110 active:scale-[0.98] disabled:opacity-50"
          >
            {busy ? "Удаляем…" : "Удалить аккаунт"}
          </button>
          <button
            type="button"
            onClick={close}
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
