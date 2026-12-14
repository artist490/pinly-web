"use client";

// Группы (сообщества): поиск, фильтр видимости, скрытие и удаление.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiAdminGroupAction, apiAdminGroups, type AdminGroup, type AdminGroupAction } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { ActionButton, Badge, EmptyState, ErrorBanner, FilterChips, Pager, SearchBar, fmtDate } from "@/components/admin/ui";
import { ConfirmDialog } from "@/components/ui/Confirm";
import { countLabel } from "@/lib/plural";

const PAGE_SIZE = 50;

const STATUS_OPTIONS = [
  { value: "all", label: "Все" },
  { value: "visible", label: "Видимые" },
  { value: "hidden", label: "Скрытые" },
] as const;

type StatusFilter = (typeof STATUS_OPTIONS)[number]["value"];

export default function AdminGroupsPage() {
  const [groups, setGroups] = useState<AdminGroup[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<StatusFilter>("all");
  const [offset, setOffset] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState<AdminGroup | null>(null);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await apiAdminGroups({ q, status, limit: PAGE_SIZE, offset }, signal);
        setGroups(res.items);
        setTotal(res.total);
        setError(null);
      } catch {
        if (!signal?.aborted) setError("Не удалось загрузить группы.");
      } finally {
        if (!signal?.aborted) setLoaded(true);
      }
    },
    [q, status, offset],
  );

  useEffect(() => {
    // Состояние меняется только в промис-колбэках: синхронный setState в
    // эффекте даёт лишний рендер и нарушает react-hooks/set-state-in-effect.
    const controller = new AbortController();
    apiAdminGroups({ q, status, limit: PAGE_SIZE, offset }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setGroups(res.items);
        setTotal(res.total);
        setError(null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить группы.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoaded(true);
      });
    return () => controller.abort();
  }, [q, status, offset]);

  const act = async (group: AdminGroup, action: AdminGroupAction) => {
    if (busyId) return;
    setBusyId(group.id);
    setError(null);
    try {
      await apiAdminGroupAction(group.id, action);
      if (action === "delete") {
        setGroups((prev) => prev.filter((g) => g.id !== group.id));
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
    <AdminShell section="groups">
      <div className="flex flex-wrap items-center gap-3">
        <SearchBar value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="Поиск по названию и описанию" />
        <FilterChips options={STATUS_OPTIONS} value={status} onChange={(v) => { setStatus(v); setOffset(0); }} />
      </div>

      <ErrorBanner text={error} />
      {!loaded && <p className="mt-8 text-sm text-muted">Загрузка…</p>}
      {loaded && groups.length === 0 && <EmptyState text="Групп не найдено." />}

      <ul className="mt-6 space-y-3">
        {groups.map((group) => (
          <li key={group.id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-sm">
                <Link href={`/group/${group.id}`} className="font-semibold hover:text-accent-strong hover:underline">
                  {group.title}
                </Link>
                {group.isHidden && <Badge tone="danger">скрыта</Badge>}
                {group.category && <Badge>{group.category}</Badge>}
              </p>
              <p className="truncate text-xs text-muted">
                владелец: {group.owner.name} · {fmtDate(group.createdAt)} ·{" "}
                {countLabel(group.membersCount, "участник", "участника", "участников")} · {countLabel(group.pinsCount, "пин", "пина", "пинов")}
              </p>
              {group.description && <p className="mt-0.5 line-clamp-2 text-xs text-muted">{group.description}</p>}
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              {group.isHidden ? (
                <ActionButton primary onClick={() => act(group, "unhide")} disabled={busyId === group.id}>Вернуть</ActionButton>
              ) : (
                <ActionButton onClick={() => act(group, "hide")} disabled={busyId === group.id}>Скрыть</ActionButton>
              )}
              <ActionButton danger onClick={() => setConfirmDelete(group)} disabled={busyId === group.id}>Удалить</ActionButton>
            </div>
          </li>
        ))}
      </ul>

      <Pager total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />

      <ConfirmDialog
        open={confirmDelete !== null}
        title="Удалить группу?"
        body={confirmDelete ? `Группа «${confirmDelete.title}» будет удалена вместе с участниками и пинами. Действие нельзя отменить.` : ""}
        confirmLabel="Удалить группу"
        onConfirm={() => {
          if (confirmDelete) void act(confirmDelete, "delete");
          setConfirmDelete(null);
        }}
        onCancel={() => setConfirmDelete(null)}
      />
    </AdminShell>
  );
}
