"use client";

// Новый пароль по ссылке из письма. Токен читаем из адресной строки в момент
// отправки: так страница не зависит от useSearchParams и Suspense.
// После успеха сервер гасит все сессии, поэтому остаётся только войти заново.

import Link from "next/link";
import { useRef, useState } from "react";
import { apiResetPassword } from "@/lib/api/auth";
import { isStatus } from "@/lib/api/http";
import { AuthError, AuthShell, AuthSubmit } from "@/components/auth/AuthShell";
import { useAuthFlow } from "@/components/auth/useAuthFlow";
import { useUser } from "@/lib/state/session";
import { Field } from "@/components/ui/Field";

export default function ResetPasswordPage() {
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [done, setDone] = useState(false);
  const tokenRef = useRef<string | null>(null);
  const { refreshUser } = useUser();
  const { busy, error, start, fail, stop, setError } = useAuthFlow();

  const token = () => {
    if (tokenRef.current === null) {
      tokenRef.current =
        new URLSearchParams(window.location.search).get("token") ?? "";
    }
    return tokenRef.current;
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const value = token();
    if (!value) {
      setError("В ссылке нет токена. Откройте письмо и перейдите по кнопке.");
      return;
    }
    if (password.length < 8) {
      setError("Пароль должен быть не короче 8 символов.");
      return;
    }
    if (password !== repeat) {
      setError("Пароли не совпадают.");
      return;
    }
    start();
    try {
      await apiResetPassword(value, password);
      await refreshUser();
      stop();
      setDone(true);
    } catch (err) {
      fail(
        isStatus(err, 400)
          ? "Ссылка устарела или уже использована. Запросите новую."
          : "Не удалось сменить пароль. Проверьте, что сервер запущен.",
      );
    }
  };

  return (
    <AuthShell
      title={done ? "Пароль изменён" : "Новый пароль"}
      question="Нужен новый аккаунт?"
      href="/signup"
      linkLabel="Зарегистрируйтесь"
    >
      {done ? (
        <div className="mt-8 space-y-5 text-center">
          <p className="rounded-2xl bg-surface px-5 py-4 text-sm leading-relaxed">
            Все прежние сессии завершены. Войдите с новым паролем — на всех
            устройствах, где вы были авторизованы, вход больше не действует.
          </p>
          <Link
            href="/login"
            className="inline-flex min-h-11 items-center justify-center rounded-full bg-foreground px-6 text-sm font-semibold text-background"
          >
            Войти
          </Link>
        </div>
      ) : (
        <form onSubmit={submit} className="mt-8 space-y-4">
          <Field
            label="Новый пароль"
            type="password"
            autoComplete="new-password"
            minLength={8}
            required
            value={password}
            onChange={setPassword}
            hint="Не короче 8 символов."
          />
          <Field
            label="Повторите пароль"
            type="password"
            autoComplete="new-password"
            minLength={8}
            required
            value={repeat}
            onChange={setRepeat}
          />
          <AuthError message={error} />
          <AuthSubmit busy={busy} label="Сохранить пароль" busyLabel="Сохраняем…" />
        </form>
      )}
    </AuthShell>
  );
}
