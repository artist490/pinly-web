"use client";

// Очередь модерации: жалобы пользователей и апелляции авторов. Логика та же,
// что была на единственной странице админки, — теперь это один из разделов.

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  apiAdminAppeals,
  apiAdminReports,
  apiResolveAppeal,
  apiResolveReport,
  type AdminAppeal,
  type AdminReport,
  type AppealAction,
  type ResolveAction,
} from "@/lib/api/moderation";
import { AdminShell } from "@/components/admin/AdminShell";
import { timeAgo } from "@/lib/time";

const REASON_LABELS: Record<string, string> = {
  spam: "спам или реклама",
  copyright: "авторские права",
  offensive: "неуместный контент",
};

const TARGET_HREFS: Record<AdminReport["targetType"], (id: string) => string> = {
  pin: (id) => `/pin/${id}`,
  board: (id) => `/board/${id}`,
  user: (id) => `/profile/${id}`,
  group: (id) => `/group/${id}`,
};

function primaryAction(report: AdminReport): ResolveAction | null {
  if (report.targetType === "pin") return "hide_pin";
  if (report.targetType === "board" || report.targetType === "user" || report.targetType === "group") return "ban_user";
  return null;
}

const PRIMARY_LABELS: Record<ResolveAction, string> = {
  hide_pin: "Скрыть пин",
  ban_user: "Заблокировать аккаунт",
  dismiss: "Отклонить",
};

function ReportRow({
  report,
  onResolve,
  busy,
}: {
  report: AdminReport;
  onResolve: (id: string, action: ResolveAction) => void;
  busy: boolean;
}) {
  const href = TARGET_HREFS[report.targetType](report.targetId);
  const primary = primaryAction(report);
  const targetLabel =
    report.targetType === "pin"
      ? "Пин"
      : report.targetType === "board"
        ? "Доска"
        : report.targetType === "group"
          ? "Группа"
          : "Профиль";
  return (
    <li className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-sm">
          <span className="font-semibold">{targetLabel}: </span>
          {report.target.exists ? (
            <Link href={href} className="hover:text-accent-strong hover:underline">
              {report.target.title ?? report.targetId}
            </Link>
          ) : (
            <span className="text-muted">{report.targetId} (цель уже удалена)</span>
          )}
          {report.autoReview && (
            <span className="ml-2 rounded-full bg-surface-hover px-2 py-0.5 text-xs font-semibold text-muted">
              авто
            </span>
          )}
        </p>
        <p className="mt-0.5 text-xs text-muted">
          Причина: {REASON_LABELS[report.reason] ?? report.reason} · {timeAgo(report.createdAt)}
          {report.target.hidden && " · цель уже скрыта или заблокирована"}
          {report.autoReview && " · пин скрыт автоматически, «Отклонить» вернёт его в ленту"}
        </p>
        {report.autoReview && report.detail && (
          <p className="mt-0.5 text-xs text-muted">{report.detail}</p>
        )}
      </div>
      <div className="flex shrink-0 gap-2">
        {primary && report.target.exists && (
          <button
            type="button"
            onClick={() => onResolve(report.id, primary)}
            disabled={busy}
            className="min-h-11 rounded-full bg-danger px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-40"
          >
            {PRIMARY_LABELS[primary]}
          </button>
        )}
        <button
          type="button"
          onClick={() => onResolve(report.id, "dismiss")}
          disabled={busy}
          className="min-h-11 rounded-full px-4 py-2 text-sm font-semibold hover:bg-surface-hover disabled:opacity-40"
        >
          Отклонить
        </button>
      </div>
    </li>
  );
}

function AppealRow({
  appeal,
  busy,
  onResolve,
}: {
  appeal: AdminAppeal;
  busy: boolean;
  onResolve: (id: string, action: AppealAction) => void;
}) {
  return (
    <li className="rounded-2xl bg-surface-card px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={`/pin/${appeal.pinId}`} className="text-sm font-semibold hover:underline">
          {appeal.pinTitle || appeal.pinId}
        </Link>
        <span className="text-xs text-muted">автор: {appeal.author}</span>
      </div>
      {appeal.text ? <p className="mt-1 text-sm">{appeal.text}</p> : null}
      <p className="mt-1 text-xs text-muted">{timeAgo(appeal.createdAt)}</p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={() => onResolve(appeal.id, "restore")}
          className="min-h-11 rounded-full bg-accent-strong px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-40"
        >
          Восстановить пин
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => onResolve(appeal.id, "keep")}
          className="min-h-11 rounded-full px-4 py-2 text-sm font-semibold hover:bg-surface-hover disabled:opacity-40"
        >
          Оставить скрытие
        </button>
      </div>
    </li>
  );
}

export default function AdminModerationPage() {
  const [reports, setReports] = useState<AdminReport[]>([]);
  const [appeals, setAppeals] = useState<AdminAppeal[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiAdminReports(controller.signal)
      .then(setReports)
      .catch(() => setError("Не удалось загрузить очередь жалоб."))
      .finally(() => setLoaded(true));
    apiAdminAppeals(controller.signal)
      .then(setAppeals)
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  const resolve = async (id: string, action: ResolveAction) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiResolveReport(id, action);
      setReports((prev) => prev.filter((r) => r.id !== id));
    } catch {
      setError("Не удалось применить решение — обновите очередь и попробуйте ещё раз.");
    } finally {
      setBusy(false);
    }
  };

  const resolveAppeal = async (id: string, action: AppealAction) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiResolveAppeal(id, action);
      setAppeals((prev) => prev.filter((a) => a.id !== id));
      if (action === "restore") {
        const appeal = appeals.find((a) => a.id === id);
        if (appeal) setReports((prev) => prev.filter((r) => r.targetId !== appeal.pinId));
      }
    } catch {
      setError("Не удалось применить решение — обновите страницу и попробуйте ещё раз.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AdminShell section="moderation">
      <p className="text-sm text-muted">
        Открытые жалобы пользователей. Скрытие пина и блокировка аккаунта обратимы:
        данные остаются в базе.
      </p>

      {error && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {error}
        </p>
      )}

      {!loaded && <p className="mt-8 text-sm text-muted">Загрузка…</p>}

      {loaded && reports.length === 0 ? (
        <p className="mt-8 text-sm text-muted">Открытых жалоб нет — очередь пуста.</p>
      ) : loaded ? (
        <ul className="mt-6 space-y-3">
          {reports.map((report) => (
            <ReportRow key={report.id} report={report} onResolve={resolve} busy={busy} />
          ))}
        </ul>
      ) : null}

      <h2 className="mt-10 text-lg font-bold">Апелляции</h2>
      {appeals.length === 0 ? (
        <p className="mt-4 text-sm text-muted">Апелляций нет.</p>
      ) : (
        <ul className="mt-4 space-y-3">
          {appeals.map((appeal) => (
            <AppealRow key={appeal.id} appeal={appeal} busy={busy} onResolve={resolveAppeal} />
          ))}
        </ul>
      )}
    </AdminShell>
  );
}
