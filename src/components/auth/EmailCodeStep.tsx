"use client";

// Второй шаг регистрации и вход неподтверждённого аккаунта: код из письма.
// Сессию ставит только /api/auth/verify-email — до него человек ещё аноним.

import { useEffect, useState } from "react";
import { apiResendCode, apiVerifyEmail } from "@/lib/api/auth";
import { ApiError, isStatus } from "@/lib/api/http";
import { AuthError, AuthSubmit } from "@/components/auth/AuthShell";
import { Field } from "@/components/ui/Field";

const RESEND_S = 60;

function verifyError(err: unknown): string {
  if (isStatus(err, 429)) {
    return "Слишком много попыток. Подождите несколько минут и запросите новый код.";
  }
  if (err instanceof ApiError) {
    if (err.serverMessage === "code_expired") return "Код устарел. Запросите новый.";
    if (err.serverMessage === "too_many_attempts") {
      return "Слишком много неверных попыток. Запросите новый код.";
    }
    if (err.serverMessage === "invalid_code") return "Код не подошёл. Проверьте цифры в письме.";
    if (err.status === 503) return "Отправка писем временно недоступна. Попробуйте позже.";
  }
  return "Не удалось подтвердить почту. Попробуйте ещё раз.";
}

export function EmailCodeStep({
  email,
  intro,
  onVerified,
  onBack,
}: {
  email: string;
  intro?: string;
  onVerified: () => Promise<void> | void;
  onBack: () => void;
}) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [cooldown, setCooldown] = useState(RESEND_S);

  // обратный отсчёт до повторного письма; сервер всё равно держит свой
  // минутный интервал, здесь — чтобы человек не жал кнопку впустую
  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = window.setTimeout(() => setCooldown((v) => Math.max(0, v - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!/^\d{6}$/.test(code)) {
      setError("Введите 6 цифр из письма.");
      return;
    }
    setBusy(true);
    try {
      await apiVerifyEmail(email, code);
      await onVerified();
    } catch (err) {
      setBusy(false);
      setError(verifyError(err));
    }
  };

  const resend = async () => {
    if (busy || cooldown > 0) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiResendCode(email);
      setNotice("Письмо отправлено ещё раз. Проверьте папку «Спам».");
      setCooldown(RESEND_S);
    } catch (err) {
      setError(
        isStatus(err, 429)
          ? "Слишком часто. Подождите несколько минут."
          : "Не удалось отправить письмо. Попробуйте позже.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-8 space-y-4">
      <p className="text-sm leading-relaxed text-muted">
        {intro ?? "Мы отправили код на"}{" "}
        <span className="font-semibold text-foreground">{email}</span>.
      </p>
      <form onSubmit={submit} className="space-y-4">
        <Field
          label="Код из письма"
          value={code}
          onChange={(value) => setCode(value.replace(/\D/g, "").slice(0, 6))}
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          pattern="[0-9]{6}"
          required
          hint="6 цифр, действует 15 минут"
        />
        <AuthError message={error} />
        {notice && (
          <p role="status" className="text-sm text-accent-strong">
            {notice}
          </p>
        )}
        <AuthSubmit busy={busy} label="Подтвердить" busyLabel="Проверяем…" />
      </form>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex min-h-11 items-center text-muted hover:text-foreground"
        >
          Изменить email
        </button>
        <button
          type="button"
          onClick={resend}
          disabled={busy || cooldown > 0}
          className="inline-flex min-h-11 items-center text-accent-strong hover:underline disabled:cursor-default disabled:text-muted disabled:no-underline"
        >
          {cooldown > 0 ? `Отправить ещё раз через ${cooldown} с` : "Отправить ещё раз"}
        </button>
      </div>
    </div>
  );
}
