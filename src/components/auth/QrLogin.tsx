"use client";

// Вход по QR-коду: этот браузер показывает код, телефон подтверждает вход.
// Поток и сроки описаны в backend/qrlogin.py — здесь только опрос состояния.
//
// Код одноразовый и живёт три минуты, поэтому у панели всегда есть выход:
// «Показать новый» после истечения и «Войти по паролю» снаружи.

import { useCallback, useEffect, useRef, useState } from "react";
import { apiQrClaim, apiQrStart, apiQrStatus, type QrStart } from "@/lib/api/auth";

type Phase = "loading" | "ready" | "approved" | "expired" | "error";

// Опрос раз в 1,5 с: человек ждёт подтверждения секундами, а лишние запросы
// на таком интервале незаметны (120 запросов за всё время жизни кода).
const POLL_MS = 1500;

function clock(total: number): string {
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function QrLogin({ onDone }: { onDone: () => void | Promise<void> }) {
  const [data, setData] = useState<QrStart | null>(null);
  const [phase, setPhase] = useState<Phase>("loading");
  const [left, setLeft] = useState(0);
  const deadline = useRef(0);
  // StrictMode в dev прогоняет эффект дважды: без флага мы просили бы два
  // разных токена, и первый QR оказывался бы «мертвым».
  const requested = useRef(false);
  const onDoneRef = useRef(onDone);

  useEffect(() => {
    onDoneRef.current = onDone;
  }, [onDone]);

  const start = useCallback(async () => {
    setPhase("loading");
    setData(null);
    try {
      const res = await apiQrStart(window.location.origin);
      setData(res);
      deadline.current = Date.now() + res.expiresIn * 1000;
      setLeft(res.expiresIn);
      setPhase("ready");
    } catch {
      setPhase("error");
    }
  }, []);

  useEffect(() => {
    if (requested.current) return;
    requested.current = true;
    void start();
  }, [start]);

  // Обратный отсчёт: показываем остаток и сами переводим в «истёк».
  useEffect(() => {
    if (phase !== "ready") return;
    const id = window.setInterval(() => {
      const rest = Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000));
      setLeft(rest);
      if (rest === 0) setPhase("expired");
    }, 500);
    return () => window.clearInterval(id);
  }, [phase]);

  // Опрос: телефон подтвердил — забираем сессию и уходим дальше.
  useEffect(() => {
    if (phase !== "ready" || !data) return;
    let stopped = false;
    const id = window.setInterval(() => {
      void (async () => {
        if (stopped) return;
        try {
          const next = await apiQrStatus(data.token);
          if (stopped) return;
          if (next === "approved") {
            stopped = true;
            window.clearInterval(id);
            setPhase("approved");
            try {
              await apiQrClaim(data.token);
              await onDoneRef.current();
            } catch {
              setPhase("error");
            }
          } else if (next === "expired" || next === "claimed") {
            stopped = true;
            window.clearInterval(id);
            setPhase(next === "expired" ? "expired" : "error");
          }
        } catch {
          // сеть мигнула — попробуем на следующем тике, код от этого не портится
        }
      })();
    }, POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(id);
    };
  }, [phase, data]);

  return (
    <div className="mt-8 rounded-2xl border border-border-soft bg-surface-card p-5 text-center">
      <p className="text-sm font-semibold">Вход по QR-коду</p>

      {phase === "loading" && <p className="mt-4 text-sm text-muted">Готовим код…</p>}

      {phase === "ready" && data && (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element -- SVG от бэкенда:
              next/image не пропускает /api/auth в localPatterns */}
          <img
            src={data.imageUrl}
            alt="QR-код для входа в Pinly"
            width={208}
            height={208}
            className="mx-auto mt-4 h-52 w-52 rounded-xl bg-white p-2"
          />
          <p className="mt-4 text-sm leading-relaxed text-muted">
            Откройте камеру на телефоне, где вы уже вошли в Pinly, и наведите
            на код. Подтвердите вход — этот браузер войдёт сам.
          </p>
          <p className="mt-2 text-xs text-muted">
            Код действует ещё {clock(left)}
          </p>
        </>
      )}

      {phase === "approved" && (
        <p className="mt-4 text-sm font-semibold text-accent-strong">
          Подтверждено, входим…
        </p>
      )}

      {phase === "expired" && (
        <>
          <p className="mt-4 text-sm text-muted">Код устарел — покажите новый.</p>
          <button
            type="button"
            onClick={() => void start()}
            className="mt-4 inline-flex min-h-11 items-center rounded-full bg-foreground px-5 text-sm font-semibold text-background transition-transform duration-150 ease-pop active:scale-[0.98]"
          >
            Показать новый код
          </button>
        </>
      )}

      {phase === "error" && (
        <>
          <p className="mt-4 text-sm text-danger">
            Не удалось получить код. Проверьте, что сервер доступен.
          </p>
          <button
            type="button"
            onClick={() => void start()}
            className="mt-4 inline-flex min-h-11 items-center rounded-full bg-foreground px-5 text-sm font-semibold text-background transition-transform duration-150 ease-pop active:scale-[0.98]"
          >
            Попробовать снова
          </button>
        </>
      )}
    </div>
  );
}
