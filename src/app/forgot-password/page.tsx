"use client";

// Запрос ссылки сброса. Сервер намеренно отвечает одинаково для любого адреса:
// по ответу нельзя узнать, зарегистрирован e-mail или нет.

import { useState } from "react";
import { apiForgotPassword } from "@/lib/api/auth";
import { AuthError, AuthShell, AuthSubmit } from "@/components/auth/AuthShell";
import { useAuthFlow } from "@/components/auth/useAuthFlow";
import { Field } from "@/components/ui/Field";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const { busy, error, start, fail, stop } = useAuthFlow();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    start();
    try {
      await apiForgotPassword(email);
      stop();
      setSent(true);
    } catch {
      fail("Не удалось отправить письмо. Проверьте, что сервер запущен.");
    }
  };

  return (
    <AuthShell
      title="Забыли пароль?"
      question="Вспомнили пароль?"
      href="/login"
      linkLabel="Войти"
    >
      {sent ? (
        <div className="mt-8 rounded-2xl bg-surface px-5 py-4 text-sm leading-relaxed">
          Если такой адрес зарегистрирован, мы отправили на него ссылку для
          сброса. Она действует 30 минут и срабатывает один раз. Проверьте
          папку «Спам», если письма нет.
        </div>
      ) : (
        <form onSubmit={submit} className="mt-8 space-y-4">
          <p className="text-sm leading-relaxed text-muted">
            Укажите почту аккаунта — пришлём ссылку, по которой можно задать
            новый пароль.
          </p>
          <Field
            label="Email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={setEmail}
          />
          <AuthError message={error} />
          <AuthSubmit busy={busy} label="Отправить ссылку" busyLabel="Отправляем…" />
        </form>
      )}
    </AuthShell>
  );
}
