"use client";

// Сигнал о злоупотреблениях. Для вошедших — настоящая жалоба в очередь
// модерации (POST /api/reports, дедуп по цели на стороне бэкенда); для
// анонимов — событие report, которое владелец читает в сводке: требовать
// вход ради одного клика — значит терять сигнал целиком.
//
// variant="menuitem" — тот же сигнал, но строкой в чужом меню (страница пина
// держит «Пожаловаться» в меню «…», чтобы не вешать ссылку под описанием).

import { useEffect, useState } from "react";
import { track } from "@/lib/track";
import { apiReport, type ReportReason, type ReportTargetType } from "@/lib/api/moderation";
import { useUser } from "@/lib/state/session";
import { useToast } from "@/components/ui/Toast";
import { IconFlag } from "@/components/ui/Icons";

const REASONS: { value: ReportReason; label: string }[] = [
  { value: "spam", label: "Спам или реклама" },
  { value: "copyright", label: "Нарушает авторские права" },
  { value: "offensive", label: "Неуместный контент" },
];

export function ReportButton({
  pin,
  board,
  variant = "button",
  onOpened,
  onDone,
}: {
  pin?: string;
  board?: string;
  variant?: "button" | "menuitem";
  onOpened?: () => void;
  onDone?: () => void;
}) {
  const { user } = useUser();
  const { show } = useToast();
  const [open, setOpen] = useState(false);
  // Причина выбрана, но жалоба ещё не ушла: подтверждение — последний шаг.
  const [pending, setPending] = useState<(typeof REASONS)[number] | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const asMenuItem = variant === "menuitem";

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setPending(null);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  if (done && !asMenuItem) {
    // «Спасибо за обращение» было бы обещанием разобраться, которого у сервиса
    // нет: честно говорим, что именно произошло и кто это увидит.
    return (
      <p role="status" className="text-xs text-muted">
        {done}. Разберётся администрация сервиса.
      </p>
    );
  }

  const send = async (reason: (typeof REASONS)[number]) => {
    setOpen(false);
    setPending(null);
    const target: { type: ReportTargetType; id: string } | null = pin
      ? { type: "pin", id: pin }
      : board
        ? { type: "board", id: board }
        : null;
    const note = (text: string) => {
      setDone(text);
      // В чужом меню строка «Отмечено» уже закрыта — говорим тостом
      // и просим родителя закрыть меню: подтверждение больше не нужно.
      if (asMenuItem) show(text);
      onDone?.();
    };
    if (!user || !target) {
      // аноним: сигнал уходит в события, как и раньше
      track.report({ pin, board }, reason.value);
      note(`Отмечено: ${reason.label.toLowerCase()}`);
      return;
    }
    try {
      const { duplicate } = await apiReport(target.type, target.id, reason.value);
      note(
        duplicate
          ? "Эта жалоба уже в очереди"
          : `Жалоба отправлена: ${reason.label.toLowerCase()}`,
      );
    } catch {
      setError(true);
    }
  };

  return (
    <div className={asMenuItem ? "" : "relative"}>
      <button
        type="button"
        role={asMenuItem ? "menuitem" : undefined}
        onClick={() => {
          setOpen((v) => !v);
          onOpened?.();
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        className={
          asMenuItem
            ? "flex min-h-11 w-full items-center gap-3 rounded-2xl px-3 text-left text-sm font-medium hover:bg-surface-hover"
            : "min-h-11 rounded-full px-3 text-xs text-muted hover:text-danger"
        }
      >
        {asMenuItem && <IconFlag size={18} />}
        Пожаловаться
      </button>

      {error && (
        <p role="alert" className="px-3 text-xs text-danger">
          Не удалось отправить жалобу.
        </p>
      )}

      {open && (
        <>
          <button
            type="button"
            aria-label="Закрыть меню жалобы"
            className="fixed inset-0 z-40 cursor-default"
            onClick={() => {
              setOpen(false);
              setPending(null);
            }}
          />
          <div
            role="menu"
            className={`animate-pop absolute z-50 w-64 rounded-2xl bg-background p-2 shadow-overlay ring-1 ring-border-soft ${
              asMenuItem ? "right-0 top-12" : "right-0 top-10"
            }`}
          >
            {pending ? (
              <div className="px-1 py-1">
                <p className="px-1 pb-3 text-sm">
                  Отправить жалобу: «{pending.label.toLowerCase()}»?
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setPending(null)}
                    className="min-h-11 flex-1 rounded-full bg-surface px-3 text-sm font-semibold hover:bg-surface-hover"
                  >
                    Отмена
                  </button>
                  <button
                    type="button"
                    onClick={() => void send(pending)}
                    className="min-h-11 flex-1 rounded-full bg-accent-fill px-3 text-sm font-semibold text-accent-on hover:brightness-110"
                  >
                    Отправить
                  </button>
                </div>
              </div>
            ) : (
              <>
                <p className="px-2 pb-1 text-xs font-semibold uppercase tracking-wide text-muted">
                  Что с этим не так?
                </p>
                {REASONS.map((reason) => (
                  <button
                    key={reason.value}
                    type="button"
                    role="menuitem"
                    onClick={() => setPending(reason)}
                    className="flex min-h-11 w-full items-center rounded-xl px-2 text-left text-sm hover:bg-surface-hover"
                  >
                    {reason.label}
                  </button>
                ))}
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
