"use client";

// Смена пароля: старый пароль обязателен, после смены сервер гасит все
// сессии — включая текущую. Поэтому дальше предлагаем войти заново с новым
// паролем: человек сразу запоминает его, а угнанная сессия уже бесполезна.

import { useRouter } from "next/navigation";
import { useState } from "react";
import { apiChangePassword, apiLogin } from "@/lib/api/auth";
import { ApiError, isStatus } from "@/lib/api/http";
import { useUser } from "@/lib/state/session";

export function PasswordForm({ email }: { email: string }) {
  const { refreshUser, signOut } = useUser();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [changed, setChanged] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPassword !== repeat) {
      setError("Новый пароль не совпадает с повтором.");
      return;
    }
    setBusy(true);
    setError(null);
    // Шаг 1: смена пароля. Ошибки здесь означают, что пароль не изменён.
    try {
      await apiChangePassword(oldPassword, newPassword);
    } catch (err) {
      setBusy(false);
      setError(
        isStatus(err, 400) &&
          err instanceof ApiError &&
          err.serverMessage === "bad_credentials"
          ? "Старый пароль неверный."
          : isStatus(err, 400)
            ? "Новый пароль — от 8 символов."
            : isStatus(err, 429)
              ? "Слишком много попыток. Подождите немного."
              : "Сервер недоступен. Попробуйте позже.",
      );
      return;
    }

    // Пароль изменён — сервер уже погасил все сессии, включая текущую.
    // Дальше сбой любого шага не должен запирать человека в мёртвой сессии.
    setChanged(true);
    setOldPassword("");
    setNewPassword("");
    setRepeat("");

    // Шаг 2: тихо перелогиниваемся с новым паролем, чтобы не гнать на /login.
    try {
      await apiLogin(email, newPassword);
      await refreshUser();
      router.refresh();
      setOpen(false);
    } catch {
      // Автовход не удался (сеть/сервер): локальную сессию гасим сами и
      // честно говорим, что пароль уже новый.
      await signOut();
      setError("Пароль изменён — войдите заново с новым паролем.");
    }
    setBusy(false);
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`profile-btn profile-btn-sm ${changed ? "profile-btn-ghost" : "profile-btn-secondary"}`}
      >
        {changed ? "Пароль изменён" : "Сменить пароль"}
      </button>
    );
  }

  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="w-full max-w-xs space-y-4 rounded-2xl bg-surface p-4"
    >
      <p className="text-sm font-semibold">Смена пароля</p>
      <input
        type="password"
        value={oldPassword}
        onChange={(e) => setOldPassword(e.target.value)}
        placeholder="Старый пароль"
        aria-label="Старый пароль"
        required
        autoComplete="current-password"
        className="h-11 w-full rounded-full bg-background px-4 text-sm outline-none placeholder:text-muted focus:ring-2 focus:ring-accent/40"
      />
      <input
        type="password"
        value={newPassword}
        onChange={(e) => setNewPassword(e.target.value)}
        placeholder="Новый пароль (от 8 символов)"
        aria-label="Новый пароль"
        required
        minLength={8}
        autoComplete="new-password"
        className="h-11 w-full rounded-full bg-background px-4 text-sm outline-none placeholder:text-muted focus:ring-2 focus:ring-accent/40"
      />
      <input
        type="password"
        value={repeat}
        onChange={(e) => setRepeat(e.target.value)}
        placeholder="Повторите новый пароль"
        aria-label="Повторите новый пароль"
        required
        minLength={8}
        autoComplete="new-password"
        className="h-11 w-full rounded-full bg-background px-4 text-sm outline-none placeholder:text-muted focus:ring-2 focus:ring-accent/40"
      />
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy}
          className="profile-btn profile-btn-primary flex-1"
        >
          {busy ? "Меняем…" : "Сменить пароль"}
        </button>
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            setError(null);
          }}
          className="profile-btn profile-btn-ghost"
        >
          Отмена
        </button>
      </div>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </form>
  );
}
