"use client";

// Фоновые задачи: очередь, упавшие задачи и действия над ними
// (повтор, отмена, удаление строки).

import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { apiAdminJobAction, apiAdminJobs, type AdminJob, type AdminJobAction } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { ActionButton, Badge, EmptyState, ErrorBanner, FilterChips, Pager, fmtDate } from "@/components/admin/ui";

const PAGE_SIZE = 50;

const STATUS_OPTIONS = [
  { value: "all", label: "Все" },
  { value: "queued", label: "В очереди" },
  { value: "running", label: "Выполняются" },
  { value: "failed", label: "Упавшие" },
] as const;

type StatusFilter = (typeof STATUS_OPTIONS)[number]["value"];

const KIND_LABELS: Record<string, string> = {
  vectorize: "Векторизация пина",
  autoreview: "Авто-модерация",
  alt: "Alt-описание",
};

function statusBadge(status: string) {
  if (status === "failed") return <Badge tone="danger">упала</Badge>;
  if (status === "running") return <Badge tone="accent">выполняется</Badge>;
  if (status === "queued") return <Badge>в очереди</Badge>;
  return <Badge>{status}</Badge>;
}

export default function AdminJobsPage() {
  return (
    <Suspense fallback={<p className="py-20 text-center text-sm text-muted">Загрузка…</p>}>
      <AdminJobsInner />
    </Suspense>
  );
}

function AdminJobsInner() {
  const searchParams = useSearchParams();
  const initialStatus = (searchParams.get("status") as StatusFilter) || "all";
  const [jobs, setJobs] = useState<AdminJob[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusFilter>(initialStatus);
  const [offset, setOffset] = useState(0);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await apiAdminJobs({ status, limit: PAGE_SIZE, offset }, signal);
        setJobs(res.items);
        setTotal(res.total);
        setError(null);
      } catch {
        if (!signal?.aborted) setError("Не удалось загрузить задачи.");
      } finally {
        if (!signal?.aborted) setLoaded(true);
      }
    },
    [status, offset],
  );

  useEffect(() => {
    // Состояние меняется только в промис-колбэках: синхронный setState в
    // эффекте даёт лишний рендер и нарушает react-hooks/set-state-in-effect.
    const controller = new AbortController();
    apiAdminJobs({ status, limit: PAGE_SIZE, offset }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setJobs(res.items);
        setTotal(res.total);
        setError(null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить задачи.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoaded(true);
      });
    return () => controller.abort();
  }, [status, offset]);

  const act = async (job: AdminJob, action: AdminJobAction) => {
    if (busyId) return;
    setBusyId(job.id);
    setError(null);
    try {
      await apiAdminJobAction(job.id, action);
      if (action === "delete") {
        setJobs((prev) => prev.filter((j) => j.id !== job.id));
        setTotal((t) => Math.max(0, t - 1));
      } else {
        await load();
      }
    } catch {
      setError("Не удалось применить действие — обновите список и попробуйте ещё раз.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <AdminShell section="jobs">
      <FilterChips options={STATUS_OPTIONS} value={status} onChange={(v) => { setStatus(v); setOffset(0); }} />

      <ErrorBanner text={error} />
      {!loaded && <p className="mt-8 text-sm text-muted">Загрузка…</p>}
      {loaded && jobs.length === 0 && <EmptyState text="Задач не найдено." />}

      <ul className="mt-6 space-y-3">
        {jobs.map((job) => (
          <li key={job.id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-semibold">{KIND_LABELS[job.kind] ?? job.kind}</span>
                {statusBadge(job.status)}
                <span className="text-xs text-muted">
                  попытки: {job.attempts}/{job.maxAttempts}
                </span>
              </p>
              <p className="mt-0.5 text-xs text-muted">
                создана {fmtDate(job.createdAt)} · запуск {fmtDate(job.runAt)}
              </p>
              {job.lastError && <p className="mt-1 break-words text-xs text-danger">{job.lastError}</p>}
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              {job.status === "failed" && (
                <ActionButton primary onClick={() => act(job, "retry")} disabled={busyId === job.id}>Повторить</ActionButton>
              )}
              {job.status === "queued" && (
                <ActionButton onClick={() => act(job, "cancel")} disabled={busyId === job.id}>Отменить</ActionButton>
              )}
              <ActionButton danger onClick={() => act(job, "delete")} disabled={busyId === job.id}>Удалить</ActionButton>
            </div>
          </li>
        ))}
      </ul>

      <Pager total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
    </AdminShell>
  );
}
