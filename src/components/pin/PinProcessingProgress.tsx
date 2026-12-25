"use client";

// Трекер отложенной публикации: владелец видит, как пин проходит шаги
// обработки, и не может открыть обычную страницу пина раньше публикации.
// Живость — двумя путями: SSE-канал pins будит вкладку при смене шага,
// а опрос каждые 2 секунды страхует там, где поток недоступен.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { type Pin } from "@/lib/pin";
import { apiGetPinProcessing, apiRetryPinProcessing, type PinProcessingPayload } from "@/lib/api/pins";
import { apiFileAppeal } from "@/lib/api/moderation";
import { isStatus } from "@/lib/api/http";
import { onLive } from "@/lib/live";
import { IconArrowLeft, IconCheck, IconFlag } from "@/components/ui/Icons";
import { PinImage } from "@/components/feed/PinCard";

const STEP_LABELS: Record<string, string> = {
  prepare: "Подготовка изображения",
  moderation_local: "Цензура · локальная NSFW-модель",
  moderation_text: "Текст · мат, спам и фишинг",
  ocr: "Распознавание текста на картинке (OCR)",
  tags: "Теги · распознавание объектов (RAM++)",
  translate: "Перевод названия и описания на русский",
  alt: "Alt-описание изображения",
  duplicates: "Проверка на похожие пины",
  embeddings: "Векторы для поиска и похожих пинов",
};

const POLL_MS = 1_000;

function StepMark({ status }: { status: string }) {
  if (status === "done") {
    return (
      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-foreground text-background">
        <IconCheck size={14} />
      </span>
    );
  }
  if (status === "running") {
    return (
      <span
        aria-hidden="true"
        className="h-7 w-7 shrink-0 animate-spin rounded-full border-2 border-border-soft border-t-foreground"
      />
    );
  }
  if (status === "failed") {
    return (
      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-danger text-sm font-bold text-white">
        !
      </span>
    );
  }
  if (status === "skipped") {
    return (
      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-surface text-xs text-muted">
        —
      </span>
    );
  }
  return <span aria-hidden="true" className="h-7 w-7 shrink-0 rounded-full bg-surface ring-1 ring-border-soft" />;
}

function stepHint(step: string, status: string, detail: PinProcessingPayload["steps"][number]["detail"]): string | null {
  if (!detail) return null;
  if (typeof detail.error === "string" && detail.error) return detail.error;
  if (step === "tags") {
    if (detail.reason === "disabled") return "Модель выключена — шаг пропущен";
    if (detail.reason === "tags_full") return "Теги уже заполнены — авто-теги не добавлены";
    const added = Array.isArray(detail.added)
      ? detail.added.filter((tag): tag is string => typeof tag === "string")
      : [];
    if (added.length > 0) return `Добавлены теги: ${added.join(", ")}`;
    return status === "done" ? "Подходящих тегов не найдено" : null;
  }
  if (step === "moderation_local" && typeof detail.maxNsfw === "number") {
    const pct = Math.round(detail.maxNsfw * 100);
    if (detail.verdict === "rejected") return `Вероятность NSFW — ${pct}%`;
    if (detail.verdict === "needs_review") return `Сомнительно (NSFW ${pct}%) — решает модератор`;
    return `NSFW: ${pct}%`;
  }
  if (step === "translate") {
    if (detail.reason === "disabled") return "Локальный переводчик выключен — шаг пропущен";
    if (detail.reason === "already_ru") return "Текст уже на русском — перевод не нужен";
    return status === "done" ? "Название и описание переведены" : status === "skipped" ? "Пропущено" : null;
  }
  if (step === "ocr") {
    if (detail.reason === "disabled") return "OCR выключен (нет модели) — шаг пропущен";
    if (detail.reason === "no_classifiable_image") return "Нет картинки для распознавания";
    if (detail.reason === "no_text") return "Текст на картинке не распознан";
    if (typeof detail.chars === "number" && detail.chars > 0) {
      return `Распознано символов: ${detail.chars}`;
    }
    return status === "done" ? "Текст распознан" : status === "skipped" ? "Пропущено" : null;
  }
  if (step === "alt") {
    if (detail.reason === "no_source") return "Нет тегов и модели — alt не построен";
    if (typeof detail.alt === "string" && detail.alt) return `Alt: ${detail.alt}`;
    return status === "done" ? "Alt-описание готово" : null;
  }
  if (step === "duplicates") {
    if (detail.reason === "no_phash") return "Хэш картинки не построен";
    const matches = Array.isArray(detail.matches) ? detail.matches : [];
    if (matches.length > 0) {
      const titles = matches
        .map((item) =>
          item && typeof item === "object" && "title" in item
            ? String((item as { title?: unknown }).title ?? "")
            : "",
        )
        .filter(Boolean);
      if (titles.length > 0) return `Похожие пины: ${titles.slice(0, 2).join(", ")}`;
      return `Найдено похожих: ${matches.length}`;
    }
    return status === "done" ? "Дубликатов не найдено" : null;
  }
  if (step === "moderation_text") {
    if (detail.reason === "disabled") return "Модель выключена — шаг пропущен";
    if (typeof detail.summary === "string" && detail.summary) return detail.summary;
    const violations = detail.violations;
    if (Array.isArray(violations) && violations.length > 0) {
      const names = violations
        .map((v) => {
          if (!v || typeof v !== "object") return null;
          const type = String((v as { type?: unknown }).type ?? "");
          if (type === "toxicity") return "мат/оскорбления";
          if (type === "spam") return "спам";
          if (type === "phishing") return "фишинговая ссылка";
          return type || null;
        })
        .filter((v): v is string => Boolean(v));
      if (names.length > 0) return `Нарушение: ${names.join(", ")}`;
    }
    return status === "skipped" ? "Пропущено" : status === "done" ? "Проверка пройдена" : null;
  }
  if (detail.reason === "disabled") return "Модель выключена — шаг пропущен";
  if (detail.reason === "no_classifiable_image") return "Нет картинки для проверки — шаг пропущен";
  if (detail.reason === "moderation verdict") return "Пропущено по вердикту цензуры";
  return status === "skipped" ? "Пропущено" : null;
}

export function PinProcessingProgress({ pin }: { pin: Pin }) {
  const router = useRouter();
  const [data, setData] = useState<PinProcessingPayload | null>(() =>
    pin.processing ? { pin, ...pin.processing } : null,
  );
  const [loadError, setLoadError] = useState<string | null>(null);
  const [appealText, setAppealText] = useState("");
  const [appealSent, setAppealSent] = useState(false);
  const [appealError, setAppealError] = useState<string | null>(null);
  const [appealBusy, setAppealBusy] = useState(false);
  const [retryBusy, setRetryBusy] = useState(false);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const fresh = await apiGetPinProcessing(pin.id, signal);
        setData(fresh);
        setLoadError(null);
        return fresh;
      } catch (err) {
        if ((err as Error)?.name !== "AbortError") {
          setLoadError(
            isStatus(err, 404)
              ? "Пин не найден или ещё не ваш."
              : "Не удалось получить статус обработки.",
          );
        }
        return null;
      }
    },
    [pin.id],
  );

  useEffect(() => {
    const controller = new AbortController();
    // состояние приходит из промиса — не синхронный setState в теле эффекта
    apiGetPinProcessing(pin.id, controller.signal)
      .then((fresh) => {
        setData(fresh);
        setLoadError(null);
      })
      .catch((err) => {
        if ((err as Error)?.name === "AbortError") return;
        setLoadError(
          isStatus(err, 404)
            ? "Пин не найден или ещё не ваш."
            : "Не удалось получить статус обработки.",
        );
      });
    return () => controller.abort();
  }, [pin.id]);

  // Пока обработка идёт — опрос; SSE-канал pins будит раньше опроса.
  const processing = data?.status === "processing";
  useEffect(() => {
    if (!processing) return;
    const timer = setInterval(() => void load(), POLL_MS);
    const off = onLive("pins", () => void load());
    return () => {
      clearInterval(timer);
      off();
    };
  }, [processing, load]);

  // Публикация состоялась — обычная страница пина на том же адресе.
  useEffect(() => {
    if (data?.status !== "published") return;
    router.replace(`/pin/${pin.id}`);
    router.refresh();
  }, [data?.status, pin.id, router]);

  const retry = async () => {
    if (retryBusy) return;
    setRetryBusy(true);
    try {
      setData(await apiRetryPinProcessing(pin.id));
      setLoadError(null);
    } catch {
      setLoadError("Не удалось запустить обработку повторно.");
    } finally {
      setRetryBusy(false);
    }
  };

  const sendAppeal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (appealBusy || appealSent) return;
    setAppealBusy(true);
    setAppealError(null);
    try {
      await apiFileAppeal(pin.id, appealText.trim());
      setAppealSent(true);
    } catch (err) {
      setAppealError(
        isStatus(err, 409)
          ? "Апелляция по этому пину уже отправлена."
          : "Не удалось отправить апелляцию — попробуйте ещё раз.",
      );
    } finally {
      setAppealBusy(false);
    }
  };

  const shownPin = data?.pin ?? pin;
  const status = data?.status ?? pin.status;
  const steps = data?.steps ?? pin.processing?.steps ?? [];
  const completed = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const running = steps.some((s) => s.status === "running");
  const percent = steps.length
    ? Math.round(((completed + (running ? 0.5 : 0)) / steps.length) * 100)
    : 0;

  return (
    <div className="mx-auto w-full max-w-shell pb-24 sm:px-4 sm:pb-0">
      <Link
        href="/"
        className="mx-4 mt-4 inline-flex min-h-11 items-center gap-2 rounded-full px-3 text-sm font-semibold text-muted hover:bg-surface sm:mx-0 sm:px-4"
      >
        <IconArrowLeft size={16} />В ленту
      </Link>

      <section className="relative z-30 mt-2 grid gap-0 sm:mt-4 sm:gap-8 sm:rounded-3xl sm:border sm:border-border-soft sm:bg-surface-card sm:p-6 sm:shadow-card md:grid-cols-2">
        <div className="w-full md:m-auto">
          <PinImage
            pin={shownPin}
            wrapperClassName="rounded-none sm:rounded-2xl"
            className="w-full rounded-none sm:rounded-2xl"
          />
        </div>

        <div className="flex flex-col px-4 pt-3 sm:px-0 sm:py-2" aria-live="polite">
          <h1 className="text-2xl font-extrabold leading-snug sm:text-3xl">
            {status === "rejected"
              ? "Пин отклонён модерацией"
              : status === "needs_review"
                ? "Пин на проверке у модератора"
                : status === "failed"
                  ? "Не удалось обработать пин"
                  : status === "published"
                    ? "Пин опубликован"
                    : "Пин обрабатывается"}
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            {shownPin.title}
            {status === "processing" &&
              " — пин станет публичным только после того, как закончатся все шаги. Пока что он виден только вам."}
            {status === "needs_review" &&
              " — локальная модель не уверена в изображении, решение примет модератор. Пин пока нигде не публикуется."}
            {status === "rejected" &&
              " — автоматическая модерация не пропустила изображение или текст. Если это ошибка, отправьте апелляцию."}
            {status === "failed" &&
              " — обработка остановилась на ошибке. Пин не опубликован; можно запустить обработку заново."}
            {status === "published" && " — открываем страницу пина."}
          </p>

          {loadError && (
            <p role="alert" className="mt-3 text-sm text-danger">
              {loadError}
            </p>
          )}

          <div
            role="progressbar"
            aria-valuenow={percent}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Прогресс обработки пина"
            className="mt-5 h-2 overflow-hidden rounded-full bg-surface"
          >
            <div
              className="h-full rounded-full bg-foreground transition-all duration-500"
              style={{ width: `${percent}%` }}
            />
          </div>

          <ol className="mt-5 space-y-3">
            {steps.map((step) => {
              const hint = stepHint(step.step, step.status, step.detail);
              return (
                <li key={step.step} className="flex items-center gap-3">
                  <StepMark status={step.status} />
                  <div className="min-w-0">
                    <p className="text-sm font-semibold">{STEP_LABELS[step.step] ?? step.step}</p>
                    {hint && <p className="text-xs text-muted">{hint}</p>}
                  </div>
                </li>
              );
            })}
            {steps.length === 0 && !loadError && (
              <li className="text-sm text-muted">Запускаем обработку…</li>
            )}
          </ol>

          {status === "failed" && (
            <button
              type="button"
              onClick={() => void retry()}
              disabled={retryBusy}
              className="mt-6 w-full rounded-full bg-foreground py-3 text-sm font-semibold text-background hover:brightness-110 disabled:opacity-50"
            >
              {retryBusy ? "Запускаем…" : "Повторить обработку"}
            </button>
          )}

          {status === "rejected" && (
            <form onSubmit={sendAppeal} className="mt-6 rounded-2xl bg-surface p-4">
              <p className="flex items-center gap-2 text-sm font-semibold">
                <IconFlag size={16} /> Считаете, что это ошибка?
              </p>
              <textarea
                value={appealText}
                onChange={(e) => setAppealText(e.target.value)}
                rows={3}
                maxLength={1000}
                placeholder="Пара слов о пине — модератор посмотрит"
                className="mt-3 w-full resize-none rounded-xl bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-accent/40"
              />
              {appealError && (
                <p role="alert" className="mt-2 text-sm text-danger">
                  {appealError}
                </p>
              )}
              <button
                type="submit"
                disabled={appealBusy || appealSent}
                className="mt-3 w-full rounded-full bg-foreground py-2.5 text-sm font-semibold text-background hover:brightness-110 disabled:opacity-50"
              >
                {appealSent ? "Апелляция отправлена" : appealBusy ? "Отправляем…" : "Отправить апелляцию"}
              </button>
              {appealSent && (
                <p className="mt-2 text-xs text-muted">
                  Модератор получит её в очередь апелляций и вернёт ответ здесь же, на странице пина.
                </p>
              )}
            </form>
          )}

        </div>
      </section>
    </div>
  );
}
