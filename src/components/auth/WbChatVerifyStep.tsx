"use client";

// Подтверждение почты через WB Chat-бота: получить одноразовый код, отправить
// боту «/start КОД», затем забрать сессию. Аналог EmailCodeStep для людей,
// которым проще написать в мессенджер, чем ждать письмо.

import { useState } from "react";
import {
  apiWbChatVerifyClaim,
  apiWbChatVerifyStart,
  type WbChatVerifyStart,
} from "@/lib/api/auth";
import { ApiError, isStatus } from "@/lib/api/http";
import { AuthError } from "@/components/auth/AuthShell";
import { WbChatLogo } from "@/components/ui/WbChatLogo";

function formatBot(name: string | undefined, url: string | undefined): string {
  return name || url ? name || "Pinly" : "Pinly";
}

export function WbChatVerifyStep({
  email,
  password,
  onVerified,
  onBack,
}: {
  email: string;
  password: string;
  onVerified: () => Promise<void> | void;
  onBack: () => void;
}) {
  const [start, setStart] = useState<WbChatVerifyStart | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const begin = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiWbChatVerifyStart(email, password);
      if (res.alreadyVerified) {
        await onVerified();
        return;
      }
      if (!res.code) {
        setError("Сервер не выдал код. Попробуйте ещё раз.");
        return;
      }
      setStart(res);
    } catch (err) {
      if (isStatus(err, 503)) {
        setError("WB Chat-бот выключен на сервере. Активируйте почту кодом из письма.");
      } else if (err instanceof ApiError && err.status === 403) {
        setError("Неверный email или пароль для активации.");
      } else {
        setError("Не удалось начать активацию через WB Chat. Попробуйте позже.");
      }
    } finally {
      setBusy(false);
    }
  };

  const check = async () => {
    if (!start?.code) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiWbChatVerifyClaim(start.code);
      if (res.status === "pending") {
        setNotice(
          "Бот ещё не подтвердил код. Отправьте команду /start с кодом в чат WB Chat и нажмите снова.",
        );
      } else {
        await onVerified();
      }
    } catch (err) {
      if (isStatus(err, 400)) {
        setError("Код не подошёл или истёк. Запросите новый.");
      } else {
        setError("Не удалось проверить подтверждение. Попробуйте ещё раз.");
      }
    } finally {
      setBusy(false);
    }
  };

  const copyCode = async () => {
    if (!start?.code) return;
    try {
      await navigator.clipboard.writeText(start.code);
      setNotice("Код скопирован.");
    } catch {
      setNotice("Не удалось скопировать — выделите код вручную.");
    }
  };

  if (!start) {
    return (
      <div className="mt-8 space-y-4">
        <div className="flex items-center gap-2.5">
          <WbChatLogo size={32} className="h-8 w-8 shrink-0" />
          <span className="text-base font-semibold">WB Chat</span>
        </div>
        <p className="text-sm leading-relaxed text-muted">
          Активируйте аккаунт через{" "}
          <span className="font-semibold text-foreground">WB Chat</span>: получите
          одноразовый код и отправьте его боту командой{" "}
          <code className="font-mono">/start КОД</code>. Подтверждение придёт из
          чата, письмо не нужно.
        </p>
        <AuthError message={error} />
        {notice && (
          <p role="status" className="text-sm text-accent-strong">
            {notice}
          </p>
        )}
        <button
          type="button"
          onClick={() => void begin()}
          disabled={busy}
          className="flex w-full items-center justify-center gap-2 rounded-full bg-foreground py-3 text-sm font-semibold text-background transition-transform duration-150 ease-pop hover:brightness-110 active:scale-[0.98] disabled:opacity-50"
        >
          <WbChatLogo size={24} className="h-6 w-6 shrink-0" />
          {busy ? "Получаем код…" : "Получить код в WB Chat"}
        </button>
        <button
          type="button"
          onClick={onBack}
          className="inline-flex min-h-11 items-center text-sm text-muted hover:text-foreground"
        >
          Подтвердить кодом из письма
        </button>
      </div>
    );
  }

  const botName = formatBot(start.botName, start.botUrl);

  return (
    <div className="mt-8 space-y-4">
      <div className="flex items-center gap-2.5">
        <WbChatLogo size={32} className="h-8 w-8 shrink-0" />
        <span className="text-base font-semibold">WB Chat</span>
      </div>
      <p className="text-sm leading-relaxed text-muted">
        Отправьте боту{" "}
        <span className="font-semibold text-foreground">{botName}</span> в WB Chat
        команду <code className="font-mono">/start КОД</code>. Действует 10 минут,
        одноразовый.
      </p>

      <div className="rounded-2xl border border-border-soft bg-surface-hover p-4">
        <p className="text-xs text-muted">Одноразовый код для бота:</p>
        <p className="mt-1 font-mono text-2xl font-extrabold tracking-[0.2em]">
          {start.code}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void copyCode()}
            className="min-h-11 rounded-full bg-foreground px-5 text-sm font-semibold text-background hover:opacity-90"
          >
            Скопировать код
          </button>
          {start.botUrl && (
            <a
              href={start.botUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-11 items-center rounded-full border border-border-soft px-5 text-sm font-semibold hover:bg-surface-hover"
            >
              Открыть бота
            </a>
          )}
        </div>
      </div>

      <AuthError message={error} />
      {notice && (
        <p role="status" className="text-sm text-accent-strong">
          {notice}
        </p>
      )}

      <button
        type="button"
        onClick={() => void check()}
        disabled={busy}
        className="w-full rounded-full bg-foreground py-3 text-sm font-semibold text-background transition-transform duration-150 ease-pop hover:brightness-110 active:scale-[0.98] disabled:opacity-50"
      >
        {busy ? "Проверяем…" : "Проверить подтверждение"}
      </button>
      <button
        type="button"
        onClick={() => setStart(null)}
        className="inline-flex min-h-11 items-center text-sm text-muted hover:text-foreground"
      >
        Другой способ: код из письма
      </button>
    </div>
  );
}