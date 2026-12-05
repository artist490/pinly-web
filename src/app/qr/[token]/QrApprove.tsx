"use client";

// Подтверждение входа по QR: эту страницу открывает телефон, отсканировав код
// с компьютера. Подтвердить может только вошедший пользователь — иначе чужой
// код давал бы вход кому угодно (см. backend/qrlogin.py).
//
// Сам маршрут — серверная обёртка (page.tsx): конфигурация сегмента и Suspense
// живут там, а здесь только состояние.

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { apiMe, apiQrApprove, apiQrContext, type QrContext } from "@/lib/api/auth";
import { isStatus } from "@/lib/api/http";

type Phase = "checking" | "anon" | "ready" | "busy" | "done" | "error";

export function QrApprove() {
  const params = useParams();
  const token = typeof params.token === "string" ? params.token : "";
  const [phase, setPhase] = useState<Phase>("checking");
  const [reason, setReason] = useState("");
  // Адрес сайта из окна браузера: рендерим после монтирования, чтобы
  // prerender не отличался от hydrated-страницы.
  const [host, setHost] = useState("");
  // Браузер и IP компьютера, который просит вход: главный признак фишинга.
  const [context, setContext] = useState<QrContext | null>(null);

  // Сначала выясняем, есть ли на этом устройстве сессия: подтверждать вход
  // должен тот, кто уже вошёл.
  useEffect(() => {
    let alive = true;
    void (async () => {
      const me = await apiMe();
      if (!alive) return;
      if (me.status === "ok") {
        setPhase("ready");
        setHost(window.location.host);
        // Контекст не блокирует подтверждение: без него экран всё равно
        // покажет сайт, а сервер мог не сохранить UA у старого QR.
        void apiQrContext(token)
          .then((data) => {
            if (alive) setContext(data);
          })
          .catch(() => {});
      } else if (me.status === "anon") {
        setPhase("anon");
      } else {
        setReason("Сервер недоступен. Проверьте, что он запущен.");
        setPhase("error");
      }
    })();
    return () => {
      alive = false;
    };
  }, [token]);

  const approve = useCallback(async () => {
    setPhase("busy");
    try {
      await apiQrApprove(token);
      setPhase("done");
    } catch (err) {
      setReason(
        isStatus(err, 400)
          ? "Код устарел или уже использован. Покажите на компьютере новый."
          : "Не удалось подтвердить вход. Попробуйте ещё раз.",
      );
      setPhase("error");
    }
  }, [token]);

  // Сюда же возвращаемся после входа: без ?next телефон ушёл бы в ленту и
  // код остался бы неподтверждённым.
  const back = `/login?next=${encodeURIComponent(`/qr/${token}`)}`;
  const signup = `/signup?next=${encodeURIComponent(`/qr/${token}`)}`;

  return (
    <div className="mx-auto max-w-shell-form px-4 py-14 text-center">
      <h1 className="text-2xl font-extrabold sm:text-3xl">Вход по QR-коду</h1>

      {phase === "checking" && <p className="mt-6 text-sm text-muted">Проверяем вход…</p>}

      {phase === "anon" && (
        <>
          <p className="mt-6 text-sm leading-relaxed text-muted">
            Чтобы подтвердить вход на другом устройстве, сначала войдите в
            Pinly на этом телефоне.
          </p>
          <Link
            href={back}
            className="mt-6 inline-flex min-h-11 items-center rounded-full bg-foreground px-6 text-sm font-semibold text-background"
          >
            Войти и подтвердить
          </Link>
          <p className="mt-4 text-sm text-muted">
            Нет аккаунта?{" "}
            <Link href={signup} className="font-semibold text-accent-strong hover:underline">
              Зарегистрируйтесь
            </Link>
          </p>
        </>
      )}

      {phase === "ready" && (
        <>
          {/* Фишинг: человек должен видеть, какой сайт просит вход. Адрес
              берём из окна браузера, не из токена — подменить его снаружи
              нельзя, а посторонний домен сразу видно. */}
          <div className="mt-6 rounded-2xl bg-surface px-4 py-3 text-left text-sm leading-relaxed">
            <p>
              Запрос с сайта <span className="font-semibold">{host || "…"}</span>
            </p>
            {context && (
              <>
                <p className="mt-2 text-muted">
                  Устройство:{" "}
                  <span className="font-semibold text-foreground">{context.device}</span>
                </p>
                <p className="mt-1 text-muted">
                  IP:{" "}
                  <span className="font-mono text-foreground">{context.ip || "неизвестен"}</span>
                </p>
              </>
            )}
          </div>
          <p className="mt-3 text-sm leading-relaxed text-muted">
            Если это не ваш компьютер или не тот сайт, где вы обычно открываете
            Pinly, — не подтверждайте: вход запрашивает кто-то другой.
          </p>
          <button
            type="button"
            onClick={() => void approve()}
            className="mt-6 inline-flex min-h-11 items-center rounded-full bg-foreground px-6 text-sm font-semibold text-background transition-transform duration-150 ease-pop active:scale-[0.98]"
          >
            Подтвердить вход
          </button>
        </>
      )}

      {phase === "busy" && <p className="mt-6 text-sm text-muted">Подтверждаем…</p>}

      {phase === "done" && (
        <>
          <p className="mt-6 text-sm font-semibold text-accent-strong">
            Готово. Вернитесь к компьютеру — он войдёт сам.
          </p>
          <Link
            href="/"
            className="mt-6 inline-flex min-h-11 items-center px-4 text-sm font-semibold text-accent-strong hover:underline"
          >
            Перейти в ленту
          </Link>
        </>
      )}

      {phase === "error" && <p className="mt-6 text-sm text-danger">{reason}</p>}
    </div>
  );
}
