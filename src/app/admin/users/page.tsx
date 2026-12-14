"use client";

// Пользователи: поиск, фильтр по статусу, сортировка и действия над
// аккаунтом (блокировка, подтверждение почты, удаление через erasure).

import Link from "next/link";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { apiAdminUserAction, apiAdminUsers, type AdminUser, type AdminUserAction } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { ActionButton, Badge, EmptyState, ErrorBanner, FilterChips, Pager, SearchBar, fmtDate } from "@/components/admin/ui";
import { Avatar } from "@/components/ui/Avatar";
import { ConfirmDialog } from "@/components/ui/Confirm";
import { countLabel } from "@/lib/plural";

const PAGE_SIZE = 50;

const STATUS_OPTIONS = [
  { value: "all", label: "Все" },
  { value: "blocked", label: "Заблокированные" },
  { value: "unverified", label: "Без подтверждения" },
  { value: "verified", label: "Подтверждённые" },
] as const;

const SORT_OPTIONS = [
  { value: "created", label: "Сначала новые" },
  { value: "pins", label: "По пинам" },
  { value: "boards", label: "По доскам" },
  { value: "followers", label: "По подписчикам" },
  { value: "comments", label: "По комментариям" },
] as const;

type StatusFilter = (typeof STATUS_OPTIONS)[number]["value"];
type SortFilter = (typeof SORT_OPTIONS)[number]["value"];

export default function AdminUsersPage() {
  return (
    <Suspense fallback={<p className="py-20 text-center text-sm text-muted">Загрузка…</p>}>
      <AdminUsersInner />
    </Suspense>
  );
}

function AdminUsersInner() {
  const searchParams = useSearchParams();
  const initialStatus = (searchParams.get("status") as StatusFilter) || "all";
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<StatusFilter>(initialStatus);
  const [sort, setSort] = useState<SortFilter>("created");
  const [offset, setOffset] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState<AdminUser | null>(null);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await apiAdminUsers({ q, status, sort, limit: PAGE_SIZE, offset }, signal);
        setUsers(res.items);
        setTotal(res.total);
        setError(null);
      } catch {
        if (!signal?.aborted) setError("Не удалось загрузить пользователей.");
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
    apiAdminUsers({ q, status, sort, limit: PAGE_SIZE, offset }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setUsers(res.items);
        setTotal(res.total);
        setError(null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить пользователей.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoaded(true);
      });
    return () => controller.abort();
  }, [q, status, sort, offset]);

  const act = async (user: AdminUser, action: AdminUserAction) => {
    if (busyId) return;
    setBusyId(user.id);
    setError(null);
    try {
      await apiAdminUserAction(user.id, action);
      if (action === "delete") {
        setUsers((prev) => prev.filter((u) => u.id !== user.id));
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
    <AdminShell section="users">
      <div className="flex flex-wrap items-center gap-3">
        <SearchBar value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="Поиск по email или имени" />
        <FilterChips options={STATUS_OPTIONS} value={status} onChange={(v) => { setStatus(v); setOffset(0); }} />
      </div>
      <div className="mt-3">
        <FilterChips options={SORT_OPTIONS} value={sort} onChange={(v) => { setSort(v); setOffset(0); }} />
      </div>

      <ErrorBanner text={error} />
      {!loaded && <p className="mt-8 text-sm text-muted">Загрузка…</p>}
      {loaded && users.length === 0 && <EmptyState text="Пользователей не найдено." />}

      <ul className="mt-6 space-y-3">
        {users.map((user) => (
          <li key={user.id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3">
            <Avatar url={user.avatarUrl} size={40} />
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 text-sm">
                <Link href={`/admin/users/${user.id}`} className="font-semibold hover:text-accent-strong hover:underline">
                  {user.displayName}
                </Link>
                {user.isBlocked && <Badge tone="danger">заблокирован</Badge>}
                {!user.emailVerified && <Badge>без подтверждения</Badge>}
              </p>
              <p className="truncate text-xs text-muted">
                {user.email} · с {fmtDate(user.createdAt)} · {countLabel(user.counts.pins, "пин", "пина", "пинов")} ·{" "}
                {countLabel(user.counts.boards, "доска", "доски", "досок")} · {countLabel(user.counts.followers, "подписчик", "подписчика", "подписчиков")}
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              {user.isBlocked ? (
                <ActionButton onClick={() => act(user, "unblock")} disabled={busyId === user.id}>Разблокировать</ActionButton>
              ) : (
                <ActionButton onClick={() => act(user, "block")} disabled={busyId === user.id}>Заблокировать</ActionButton>
              )}
              {user.emailVerified ? (
                <ActionButton onClick={() => act(user, "unverify")} disabled={busyId === user.id}>Снять подтверждение</ActionButton>
              ) : (
                <ActionButton onClick={() => act(user, "verify")} disabled={busyId === user.id}>Подтвердить почту</ActionButton>
              )}
              <ActionButton danger onClick={() => setConfirmDelete(user)} disabled={busyId === user.id}>Удалить</ActionButton>
            </div>
          </li>
        ))}
      </ul>

      <Pager total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />

      <ConfirmDialog
        open={confirmDelete !== null}
        title="Удалить аккаунт?"
        body={confirmDelete ? `Аккаунт ${confirmDelete.email} и все его данные будут стёрты безвозвратно (152-ФЗ). Действие нельзя отменить.` : ""}
        confirmLabel="Удалить аккаунт"
        onConfirm={() => {
          if (confirmDelete) void act(confirmDelete, "delete");
          setConfirmDelete(null);
        }}
        onCancel={() => setConfirmDelete(null)}
      />
    </AdminShell>
  );
}
