"use client";

// Привязка WB Chat-бота в /settings: получить одноразовый код, отправить
// боту «/start КОД», дождаться статуса «привязан». Пока код на экране,
// статус опрашивается сам: человек уже ушёл в мессенджер и обратно на
// настройки не вернётся.

import { useCallback, useEffect, useState } from "react";
import {
  apiWbChatLinkCode,
  apiWbChatStatus,
  apiWbChatUnlink,
  type WbChatLinkCode,
  type WbChatStatus,
} from "@/lib/api/wbchat";
import { useToast } from "@/components/ui/Toast";
import { WbChatLogo } from "@/components/ui/WbChatLogo";

const POLL_MS = 4000;

function formatLinkedAt(ms: number): string {
  return new Date(ms).toLocaleString("ru-RU", {
    dateStyle: "short",
    timeStyle: "short",
  });
}

export function WbChatSettings() {
  const { show } = useToast();
  const [status, setStatus] = useState<WbChatStatus | null>(null);
  const [code, setCode] = useState<WbChatLinkCode | null>(null);
  const [codeExpired, setCodeExpired] = useState(false);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  // markFailed: первичная загрузка честно показывает ошибку, а тики опроса
  // не должны раз за разом ронять экран из-за единичного сбоя сети.
  const load = useCallback(async (signal?: AbortSignal, markFailed = true) => {
    try {
      const next = await apiWbChatStatus(signal);
      setStatus(next);
      setFailed(false);
      return next;
    } catch (err) {
      if ((err as Error)?.name === "AbortError") return null;
      if (markFailed) setFailed(true);
      return null;
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    // Отдельным кадром: setState синхронно в эффекте даёт каскадный рендер
    // (и запрещён линтером проекта) — тот же приём, что в SnowSettings.
    const id = window.setTimeout(() => {
      void load(controller.signal).then((next) => {
        // Код больше не нужен, если пока страница была открыта чат привязали
        // в другой вкладке.
        if (next?.linked) setCode(null);
      });
    }, 0);
    return () => {
      window.clearTimeout(id);
      controller.abort();
    };
  }, [load]);

  // Повтор после ошибки: сбрасываем failed и перечитываем статус.
  const retry = () => {
    setFailed(false);
    void load().then((next) => {
      if (next?.linked) setCode(null);
    });
  };

  // Код протух по времени: помечаем и больше не опрашиваем статус.
  useEffect(() => {
    if (!code || codeExpired || status?.linked) return;
    const ms = code.expiresAt - Date.now();
    const id = window.setTimeout(
      () => setCodeExpired(true),
      Math.max(0, ms),
    );
    return () => window.clearTimeout(id);
  }, [code, codeExpired, status?.linked]);

  // Пока показан код — проверяем, не привязался ли чат уже.
  useEffect(() => {
    if (!code || codeExpired || status?.linked) return;
    const tick = () => {
      if (document.hidden) return;
      if (Date.now() >= code.expiresAt) {
        setCodeExpired(true);
        return;
      }
      void load(undefined, false).then((next) => {
        if (next?.linked) {
          setCode(null);
          show("WB Chat привязан: уведомления придут в чат.");
        }
      });
    };
    const timer = window.setInterval(tick, POLL_MS);
    // Вернулись на вкладку — сразу проверяем, не привязали ли чат в фоне.
    const onVisibility = () => {
      if (!document.hidden) tick();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [code, codeExpired, status?.linked, load, show]);

  const getCode = async () => {
    setBusy(true);
    try {
      const next = await apiWbChatLinkCode();
      setCode(next);
      setCodeExpired(false);
    } catch {
      show("Не удалось получить код. Попробуйте ещё раз.");
    } finally {
      setBusy(false);
    }
  };

  const copyCode = async () => {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code.code);
      show("Код скопирован.");
    } catch {
      show("Не удалось скопировать код — выделите его вручную.");
    }
  };

  const unlink = async () => {
    setBusy(true);
    try {
      await apiWbChatUnlink();
      setCode(null);
      setStatus((prev) => (prev ? { ...prev, linked: false, linkedAt: null } : prev));
      show("Чат отвязан.");
    } catch {
      show("Не удалось отвязать чат.");
    } finally {
      setBusy(false);
    }
  };

  if (failed) {
    return (
      <div>
        <p className="text-sm text-muted">Настройки WB Chat недоступны: сервер не отвечает.</p>
        <button
          type="button"
          onClick={retry}
          className="mt-3 min-h-11 rounded-full border border-border-soft px-5 text-sm font-semibold hover:bg-surface-hover"
        >
          Повторить
        </button>
      </div>
    );
  }
  if (!status) {
    return <p className="text-sm text-muted">Загрузка…</p>;
  }

  if (status.linked) {
    return (
      <div>
        <p className="text-sm font-semibold">Чат привязан</p>
        <p className="mt-1 text-xs text-muted">
          {status.linkedAt
            ? `С ${formatLinkedAt(status.linkedAt)} сюда приходят уведомления Pinly.`
            : "Сюда приходят уведомления Pinly."}
          {!status.enabled && " Бот сейчас выключен на сервере."}
        </p>
        <button
          type="button"
          onClick={() => void unlink()}
          disabled={busy}
          className="mt-3 min-h-11 rounded-full border border-danger px-5 text-sm font-semibold text-danger hover:bg-danger/10 disabled:opacity-50"
        >
          Отвязать чат
        </button>
      </div>
    );
  }

  if (!status.enabled) {
    return (
      <p className="text-sm text-muted">
        WB Chat-бот выключен на сервере. Канал не мешает остальным уведомлениям.
      </p>
    );
  }

  return (
    <div>
      <p className="text-sm text-muted">
        Получите код и отправьте его боту{" "}
        <span className="font-semibold text-foreground">
          {status.botName || "Pinly"}
        </span>{" "}
        командой <code className="font-mono">/start КОД</code>. Чат привяжется сам.
      </p>

      {code ? (
        <div className="mt-3 rounded-2xl border border-border-soft bg-surface-hover p-4">
          {codeExpired ? (
            <>
              <p className="text-sm font-semibold">Срок действия кода истёк.</p>
              <p className="mt-1 text-xs text-muted">
                Получите новый код и снова отправьте боту{" "}
                <code className="font-mono">/start КОД</code>.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void getCode()}
                  disabled={busy}
                  className="min-h-11 rounded-full bg-foreground px-5 text-sm font-semibold text-background hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? "Получаем код…" : "Получить новый код"}
                </button>
                <button
                  type="button"
                  onClick={() => setCode(null)}
                  className="min-h-11 rounded-full border border-border-soft px-5 text-sm font-semibold hover:bg-surface-hover"
                >
                  Скрыть
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="text-xs text-muted">Одноразовый код, действует 10 минут:</p>
              <p className="mt-1 font-mono text-2xl font-extrabold tracking-[0.2em]">
                {code.code}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void copyCode()}
                  className="min-h-11 rounded-full bg-foreground px-5 text-sm font-semibold text-background hover:opacity-90"
                >
                  Скопировать код
                </button>
                <button
                  type="button"
                  onClick={() => setCode(null)}
                  className="min-h-11 rounded-full border border-border-soft px-5 text-sm font-semibold hover:bg-surface-hover"
                >
                  Скрыть
                </button>
              </div>
              <p className="mt-3 text-xs text-muted">
                Код одноразовый: после привязки он погаснет. Отвязать чат можно здесь же.
              </p>
            </>
          )}
        </div>
      ) : (
        <button
          type="button"
          onClick={() => void getCode()}
          disabled={busy}
          className="mt-3 inline-flex min-h-11 items-center gap-2 rounded-full bg-foreground px-5 text-sm font-semibold text-background hover:opacity-90 disabled:opacity-50"
        >
          <WbChatLogo size={24} className="h-6 w-6 shrink-0" />
          {busy ? "Получаем код…" : "Получить код"}
        </button>
      )}
    </div>
  );
}
