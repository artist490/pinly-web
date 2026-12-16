"use client";

// Пины: поиск, фильтр видимости, сортировка и действия (скрыть, вернуть,
// удалить через erasure).

import Link from "next/link";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { apiAdminPinAction, apiAdminPins, type AdminPin, type AdminPinAction } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { ActionButton, Badge, EmptyState, ErrorBanner, FilterChips, Pager, SearchBar, fmtDate } from "@/components/admin/ui";
import { ConfirmDialog } from "@/components/ui/Confirm";
import { pinImageUrl } from "@/lib/pin";
import { countLabel } from "@/lib/plural";

const PAGE_SIZE = 50;

const STATUS_OPTIONS = [
  { value: "all", label: "Все" },
  { value: "visible", label: "Видимые" },
  { value: "hidden", label: "Скрытые" },
  { value: "processing", label: "Обрабатываются" },
  { value: "needs_review", label: "На проверке" },
  { value: "rejected", label: "Отклонённые" },
  { value: "failed", label: "Ошибки" },
] as const;

const PIN_STATUS_LABELS: Record<string, string> = {
  processing: "обрабатывается",
  needs_review: "на проверке",
  rejected: "отклонён",
  failed: "ошибка обработки",
};

const SORT_OPTIONS = [
  { value: "created", label: "Сначала новые" },
  { value: "likes", label: "По лайкам" },
  { value: "saves", label: "По сохранениям" },
  { value: "comments", label: "По комментариям" },
] as const;

type StatusFilter = (typeof STATUS_OPTIONS)[number]["value"];
type SortFilter = (typeof SORT_OPTIONS)[number]["value"];

export default function AdminPinsPage() {
  return (
    <Suspense fallback={<p className="py-20 text-center text-sm text-muted">Загрузка…</p>}>
      <AdminPinsInner />
    </Suspense>
  );
}

function AdminPinsInner() {
  const searchParams = useSearchParams();
  const initialStatus = (searchParams.get("status") as StatusFilter) || "all";
  const [pins, setPins] = useState<AdminPin[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<StatusFilter>(initialStatus);
  const [sort, setSort] = useState<SortFilter>("created");
  const [offset, setOffset] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState<AdminPin | null>(null);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await apiAdminPins({ q, status, sort, limit: PAGE_SIZE, offset }, signal);
        setPins(res.items);
        setTotal(res.total);
        setError(null);
      } catch {
        if (!signal?.aborted) setError("Не удалось загрузить пины.");
      } finally {
        if (!signal?.aborted) setLoaded(true);
      }
    },
    [q, status, sort, offset],
  );

  useEffect(() => {
    // Состояние меняется только в промис-колбэках: синхронный setState в
    // эффекте даёт лишний рендер и нарушает react-hooks/set-state-in-effect.
    const controller = new AbortController();
    apiAdminPins({ q, status, sort, limit: PAGE_SIZE, offset }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setPins(res.items);
        setTotal(res.total);
        setError(null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить пины.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoaded(true);
      });
    return () => controller.abort();
  }, [q, status, sort, offset]);

  const act = async (pin: AdminPin, action: AdminPinAction) => {
    if (busyId) return;
    setBusyId(pin.id);
    setError(null);
    try {
      await apiAdminPinAction(pin.id, action);
      if (action === "delete") {
        setPins((prev) => prev.filter((p) => p.id !== pin.id));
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
    <AdminShell section="pins">
      <div className="flex flex-wrap items-center gap-3">
        <SearchBar value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="Поиск по названию, описанию, тегам" />
        <FilterChips options={STATUS_OPTIONS} value={status} onChange={(v) => { setStatus(v); setOffset(0); }} />
      </div>
      <div className="mt-3">
        <FilterChips options={SORT_OPTIONS} value={sort} onChange={(v) => { setSort(v); setOffset(0); }} />
      </div>

      <ErrorBanner text={error} />
      {!loaded && <p className="mt-8 text-sm text-muted">Загрузка…</p>}
      {loaded && pins.length === 0 && <EmptyState text="Пинов не найдено." />}

      <ul className="mt-6 space-y-3">
        {pins.map((pin) => (
          <li key={pin.id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3">
            <Link href={`/pin/${pin.id}`} className="shrink-0 overflow-hidden rounded-xl">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={pinImageUrl(pin)} alt={pin.alt || pin.title} className="h-16 w-12 object-cover" loading="lazy" />
            </Link>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-sm">
                <Link href={`/pin/${pin.id}`} className="font-semibold hover:text-accent-strong hover:underline">
                  {pin.title || pin.id}
                </Link>
                {pin.isHidden && <Badge tone="danger">скрыт</Badge>}
                {pin.status && pin.status !== "published" && (
                  <Badge tone={pin.status === "rejected" || pin.status === "failed" ? "danger" : "muted"}>
                    {PIN_STATUS_LABELS[pin.status] ?? pin.status}
                  </Badge>
                )}
                {pin.reportsCount > 0 && <Badge tone="danger">{countLabel(pin.reportsCount, "жалоба", "жалобы", "жалоб")}</Badge>}
                {pin.authorBlocked && <Badge>автор заблокирован</Badge>}
              </p>
              <p className="truncate text-xs text-muted">
                {pin.author} · {pin.authorEmail ?? ""} · {fmtDate(pin.createdAt)} · {countLabel(pin.likes, "лайк", "лайка", "лайков")} ·{" "}
                {countLabel(pin.saves ?? 0, "сохранение", "сохранения", "сохранений")} · {countLabel(pin.commentsCount, "комментарий", "комментария", "комментариев")}
              </p>
              {pin.description && <p className="mt-0.5 line-clamp-2 text-xs text-muted">{pin.description}</p>}
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              {pin.isHidden ? (
                <ActionButton primary onClick={() => act(pin, "unhide")} disabled={busyId === pin.id}>Вернуть</ActionButton>
              ) : (
                <ActionButton onClick={() => act(pin, "hide")} disabled={busyId === pin.id}>Скрыть</ActionButton>
              )}
              <ActionButton danger onClick={() => setConfirmDelete(pin)} disabled={busyId === pin.id}>Удалить</ActionButton>
            </div>
          </li>
        ))}
      </ul>

      <Pager total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />

      <ConfirmDialog
        open={confirmDelete !== null}
        title="Удалить пин?"
        body={confirmDelete ? `Пин «${confirmDelete.title || confirmDelete.id}» и все его файлы будут удалены безвозвратно.` : ""}
        confirmLabel="Удалить пин"
        onConfirm={() => {
          if (confirmDelete) void act(confirmDelete, "delete");
          setConfirmDelete(null);
        }}
        onCancel={() => setConfirmDelete(null)}
      />
    </AdminShell>
  );
}
