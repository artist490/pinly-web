"use client";

// Вход: пароль или QR-код. Сессию в обоих случаях ставит Python-бэкенд
// (httpOnly-cookie), разница только в том, кто её выдаёт — форма или телефон.

import Link from "next/link";
import { useState } from "react";
import { apiLogin } from "@/lib/api/auth";
import { ApiError, isStatus } from "@/lib/api/http";
import { AuthError, AuthShell, AuthSubmit } from "@/components/auth/AuthShell";
import { EmailCodeStep } from "@/components/auth/EmailCodeStep";
import { QrLogin } from "@/components/auth/QrLogin";
import { useAuthFlow } from "@/components/auth/useAuthFlow";
import { Field } from "@/components/ui/Field";

// ?next= — куда вернуться после входа. Так телефон, пришедший по QR,
// возвращается на страницу подтверждения, а не в ленту.
// Читаем в момент перехода, а не в эффекте: значение нужно только в обработчике
// (там window уже есть), и это избавляет от setState внутри эффекта.
// Только внутренние пути: «//evil.com» браузер понял бы как чужой сайт.
function nextPath(): string {
  const raw = new URLSearchParams(window.location.search).get("next");
  return raw && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/";
}

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  // пароль верный, но почта не подтверждена: показываем ввод кода
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  const { busy, error, start, finish, fail, stop } = useAuthFlow();

  const signIn = async (e: React.FormEvent) => {
    e.preventDefault();
    start();
    try {
      await apiLogin(email, password);
      await finish(nextPath());
    } catch (err) {
      // 403 без подтверждённой почты — не ошибка ввода: сервер уже отправил
      // код, и человеку нужно его ввести. Остальные 403 — блокировка.
      if (isStatus(err, 403) && err instanceof ApiError) {
        if (err.serverMessage === "email_not_verified") {
          stop();
          setPendingEmail(email.trim().toLowerCase());
          return;
        }
        fail("Аккаунт заблокирован модератором.");
        return;
      }
      fail(
        isStatus(err, 401)
          ? "Неверный email или пароль."
          : isStatus(err, 429)
            ? "Слишком много попыток входа. Подождите несколько минут."
            : "Сервер авторизации недоступен. Попробуйте позже.",
      );
    }
  };

  const done = () => finish(nextPath());

  return (
    <AuthShell
      title={pendingEmail ? "Проверьте почту" : "Вход в Pinly"}
      question="Нет аккаунта?"
      href="/signup"
      linkLabel="Зарегистрируйтесь"
    >
      {pendingEmail ? (
        <EmailCodeStep
          email={pendingEmail}
          intro="Почта ещё не подтверждена. Мы отправили новый код на"
          onVerified={done}
          onBack={() => setPendingEmail(null)}
        />
      ) : (
        <>
      <form onSubmit={signIn} className="mt-8 space-y-4">
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={setEmail}
        />
        <Field
          label="Пароль"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={setPassword}
        />
        <div className="flex justify-end">
          <Link
            href="/forgot-password"
            className="inline-flex min-h-9 items-center text-sm font-semibold text-accent-strong hover:underline"
          >
            Забыли пароль?
          </Link>
        </div>
        <AuthError message={error} />
        <AuthSubmit busy={busy} label="Войти" busyLabel="Входим…" />
      </form>

      <div className="mt-8 flex items-center gap-3 text-xs text-muted">
        <span className="h-px flex-1 bg-border-soft" />
        или войдите по QR-коду
        <span className="h-px flex-1 bg-border-soft" />
      </div>

      <QrLogin onDone={done} />
        </>
      )}
    </AuthShell>
  );
}
