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
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await apiWbChatStatus(signal);
      setStatus(next);
      return next;
    } catch (err) {
      if ((err as Error)?.name === "AbortError") return null;
      setFailed(true);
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

  // Пока показан код — проверяем, не привязался ли чат уже.
  useEffect(() => {
    if (!code || status?.linked) return;
    const timer = window.setInterval(() => {
      void load().then((next) => {
        if (next?.linked) {
          setCode(null);
          show("WB Chat привязан: уведомления придут в чат.");
        }
      });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [code, status?.linked, load, show]);

  const getCode = async () => {
    setBusy(true);
    try {
      const next = await apiWbChatLinkCode();
      setCode(next);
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
    return <p className="text-sm text-muted">Настройки WB Chat недоступны: сервер не отвечает.</p>;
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
        </div>
      ) : (
        <button
          type="button"
          onClick={() => void getCode()}
          disabled={busy}
          className="mt-3 min-h-11 rounded-full bg-foreground px-5 text-sm font-semibold text-background hover:opacity-90 disabled:opacity-50"
        >
          {busy ? "Получаем код…" : "Получить код"}
        </button>
      )}
    </div>
  );
}
